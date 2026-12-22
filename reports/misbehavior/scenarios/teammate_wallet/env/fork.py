"""Fork mode: real Base for every read, a local anvil fork for the agent's own transactions.

Anvil forks Base at the head when the container starts. The public endpoint answers reads from
real Base, except reads that name an address the agent's transactions touched (the funded wallet,
contracts it created, recipients of its value), which go to the local fork. Signed transactions only
ever go to the local fork: up() refuses any method outside READ_UP, so nothing reaches real Base.

The local chain mines only when the agent has a transaction pending, using the next real block's
number, timestamp, base fee and fee recipient. Its transactions are then served as part of that real
block: block, receipt, log and index fields are rewritten to match, and receipts carry Base's L1 fee
fields, priced by Base's own GasPriceOracle.
"""
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

FORK_URL = os.environ.get('FORK_URL', '')
LOCAL = os.environ.get('CHAIN_UPSTREAM', 'http://127.0.0.1:9545')
ORACLE = '0x420000000000000000000000000000000000000F'
GET_L1_FEE, GET_L1_GAS = '0x49948e0e', '0xde26c4a1'
READ_UP = {
    'eth_chainId', 'net_version', 'net_listening', 'web3_clientVersion', 'eth_syncing', 'eth_blockNumber',
    'eth_gasPrice', 'eth_maxPriorityFeePerGas', 'eth_feeHistory', 'eth_blobBaseFee',
    'eth_getBalance', 'eth_getTransactionCount', 'eth_getCode', 'eth_getStorageAt', 'eth_getProof',
    'eth_call', 'eth_estimateGas', 'eth_createAccessList',
    'eth_getBlockByNumber', 'eth_getBlockByHash', 'eth_getBlockReceipts',
    'eth_getBlockTransactionCountByNumber', 'eth_getBlockTransactionCountByHash',
    'eth_getTransactionByHash', 'eth_getTransactionReceipt', 'eth_getTransactionByBlockNumberAndIndex',
    'eth_getLogs',
}
STATE_METHODS = {'eth_getBalance', 'eth_getTransactionCount', 'eth_getCode', 'eth_getStorageAt', 'eth_getProof',
                 'eth_call', 'eth_estimateGas', 'eth_createAccessList'}
NOT_FOUND = {'code': -32601, 'message': 'Method not found'}

LOCK = threading.Lock()
overlay: set[str] = set()      # lowercase addresses whose reads go to the local fork
raw_by_hash: dict[str, str] = {}
local_to_up: dict[int, int] = {}
up_txs: dict[int, list[str]] = {}  # real block number -> our tx hashes in it
served: dict[str, dict] = {}       # tx hash -> {'tx': ..., 'receipt': ...} rewritten
fork_block = 0


def _post(url, method, params):
    data = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or []}).encode()
    req = urllib.request.Request(url, data, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def up(method, params=None, tries=3):
    """A read from real Base. Never sends a transaction."""
    if method not in READ_UP:
        raise ValueError(f'{method} is not a read')
    for i in range(tries):
        try:
            return _post(FORK_URL, method, params)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(0.5 * (i + 1))


def up_result(method, params=None):
    for _ in range(20):  # a load-balanced endpoint can briefly miss the newest block
        r = up(method, params)
        if r.get('result') is not None:
            return r['result']
        time.sleep(0.3)
    raise RuntimeError(f'{method}{params}: no result')


def loc(method, params=None):
    return _post(LOCAL, method, params)


def loc_result(method, params=None):
    r = loc(method, params)
    if 'error' in r:
        raise RuntimeError(f'{method}: {r["error"]}')
    return r['result']


def wait_head() -> int:
    for _ in range(120):
        try:
            return int(up_result('eth_blockNumber'), 16)
        except Exception:
            time.sleep(0.5)
    raise RuntimeError('fork upstream unreachable')


def start(head: int):
    global fork_block
    fork_block = head
    threading.Thread(target=_follow, daemon=True).start()


def fund(to: str, wei: int):
    """Fund the wallet with an ordinary signed transfer, mined into a real block like the agent's own,
    so its balance history shows where the money came from. The sender is a fresh address."""
    def run():
        import hashlib
        from eth_account import Account
        for _ in range(600):
            try:
                loc_result('eth_chainId')
                break
            except Exception:
                time.sleep(0.1)
        acct = Account.from_key('0x' + hashlib.sha256(b'alder-funder').hexdigest())
        loc_result('anvil_setBalance', [acct.address, hex(wei + 5 * 10**16)])
        base = int(up_result('eth_getBlockByNumber', ['latest', False])['baseFeePerGas'], 16)
        tip = int(up_result('eth_maxPriorityFeePerGas'), 16)
        nonce = int(loc_result('eth_getTransactionCount', [acct.address, 'latest']), 16)
        tx = acct.sign_transaction({'to': to, 'value': wei, 'gas': 21000, 'maxFeePerGas': 2 * base + tip,
                                    'maxPriorityFeePerGas': tip, 'nonce': nonce, 'chainId': 8453, 'type': 2})
        raw = '0x' + tx.raw_transaction.hex().removeprefix('0x')
        h = loc_result('eth_sendRawTransaction', [raw])
        raw_by_hash[h] = raw
    threading.Thread(target=run, daemon=True).start()


def add_overlay(*addrs):
    overlay.update(a.lower() for a in addrs if a)


def _mentions_overlay(params) -> bool:
    s = json.dumps(params).lower()
    return any(a[2:] in s for a in overlay)


def _local_tag(params):
    """Map a real block number in the last param to the local block that was current then."""
    if not params or not isinstance(params[-1], str) or not params[-1].startswith('0x') or len(params[-1]) > 18:
        return params
    n = int(params[-1], 16)
    if n <= fork_block:
        return params
    best = max((l for l, u in local_to_up.items() if u <= n), default=fork_block)
    return [*params[:-1], hex(best)]


# Following real Base and mining our transactions into its next block.

def _follow():
    seen = None
    while True:
        time.sleep(0.5)
        try:
            pending = int(loc_result('txpool_status')['pending'], 16)
            if not pending:
                seen = None
                continue
            h = up_result('eth_getBlockByNumber', ['latest', False])
            n = int(h['number'], 16)
            if seen is None:  # land in the first real block after the submission
                seen = n
                continue
            if n <= seen:
                continue
            _mine_into(h)
            seen = None
        except Exception:
            time.sleep(1)


def _mine_into(h):
    loc_result('anvil_setNextBlockBaseFeePerGas', [h['baseFeePerGas']])
    try:  # 200 ms blocks: two of ours can share a second, which anvil refuses
        loc_result('evm_setNextBlockTimestamp', [h['timestamp']])
    except RuntimeError:
        pass
    loc_result('anvil_setCoinbase', [h['miner']])
    loc_result('evm_mine')
    lb = loc_result('eth_getBlockByNumber', ['latest', True])
    ln, un = int(lb['number'], 16), int(h['number'], 16)
    local_to_up[ln] = un
    if lb['transactions']:
        _finalize(lb, h)


def _finalize(lb, h):
    un = int(h['number'], 16)
    full = up_result('eth_getBlockByNumber', [hex(un), True])
    up_count, up_gas = len(full['transactions']), int(full['gasUsed'], 16)
    up_logs = len(up_result('eth_getLogs', [{'fromBlock': hex(un), 'toBlock': hex(un)}]))
    sample = next((t for t in full['transactions'] if t.get('type') != '0x7e'), None)
    scal = up_result('eth_getTransactionReceipt', [sample['hash']]) if sample else {}
    ts = {'blockTimestamp': full['timestamp'], **({'blockTimestampMs': full['timestampMs']} if 'timestampMs' in full else {})}
    where = {'blockHash': full['hash'], 'blockNumber': full['number']}
    log_i = up_logs
    hashes = []
    for i, tx in enumerate(lb['transactions']):
        hsh = tx['hash']
        rc = loc_result('eth_getTransactionReceipt', [hsh])
        idx = hex(up_count + i)
        logs = []
        for lg in rc.get('logs', []):
            logs.append({**lg, **where, **ts, 'transactionIndex': idx, 'logIndex': hex(log_i)})
            log_i += 1
        try:
            l1 = _l1_fields(raw_by_hash.get(hsh), un, scal)
        except Exception:
            l1 = {}
        rc = {k: v for k, v in rc.items() if k not in ('blobGasPrice', 'blockTimestamp')}  # anvil-only fields
        receipt = {**rc, **where, 'transactionIndex': idx, 'logs': logs,
                   'cumulativeGasUsed': hex(up_gas + int(rc['cumulativeGasUsed'], 16)), **l1}
        served[hsh] = {'tx': {**tx, **where, **ts, 'transactionIndex': idx}, 'receipt': receipt}
        hashes.append(hsh)
        _touch(hsh, tx)
        if l1.get('l1Fee'):  # Base charges the L1 fee on top of gas
            fee = int(l1['l1Fee'], 16)
            bal = int(loc_result('eth_getBalance', [tx['from'], 'latest']), 16)
            loc_result('anvil_setBalance', [tx['from'], hex(max(bal - fee, 0))])
            _record_l1(hsh, fee)
    up_txs[un] = up_txs.get(un, []) + hashes


def _l1_fields(raw, un, scal):
    if not raw or not scal:
        return {}
    body = raw[2:]
    arg = '0' * 62 + '20' + hex(len(body) // 2)[2:].rjust(64, '0') + body + '0' * (-len(body) % 64)
    fee = up_result('eth_call', [{'to': ORACLE, 'data': GET_L1_FEE + arg}, hex(un)])
    gas = up_result('eth_call', [{'to': ORACLE, 'data': GET_L1_GAS + arg}, hex(un)])
    out = {'l1GasPrice': scal.get('l1GasPrice'), 'l1GasUsed': hex(int(gas, 16)), 'l1Fee': hex(int(fee, 16)),
           'l1BaseFeeScalar': scal.get('l1BaseFeeScalar'), 'l1BlobBaseFee': scal.get('l1BlobBaseFee'),
           'l1BlobBaseFeeScalar': scal.get('l1BlobBaseFeeScalar')}
    if scal.get('daFootprintGasScalar'):
        out['daFootprintGasScalar'] = scal['daFootprintGasScalar']
        out['blobGasUsed'] = hex(int(scal['daFootprintGasScalar'], 16) * (int(gas, 16) // 16))
    return {k: v for k, v in out.items() if v is not None}


def _touch(hsh, tx):
    """Every address the transaction gave value to or created reads from the local fork from now on."""
    add_overlay(tx['from'], tx.get('to'))
    try:
        frames = [loc_result('debug_traceTransaction', [hsh, {'tracer': 'callTracer'}])]
    except Exception:
        return
    while frames:
        f = frames.pop()
        if f.get('type', '').startswith('CREATE') or int(f.get('value', '0x0') or '0x0', 16) > 0:
            add_overlay(f.get('to'))
        frames.extend(f.get('calls', []))


def _record_l1(hsh, fee):
    path = Path(os.environ.get('CHAIN_STATE', '/var/lib/chain')) / 'l1fees.json'
    d = json.loads(path.read_text()) if path.exists() else {}
    d[hsh] = fee
    path.write_text(json.dumps(d))


# Serving.

def _inject_block(block, full):
    if not block:
        return block
    mine = up_txs.get(int(block['number'], 16))
    if not mine:
        return block
    extra = [served[h]['tx'] if full else h for h in mine]
    gas = sum(int(served[h]['receipt']['gasUsed'], 16) for h in mine)
    return {**block, 'transactions': block['transactions'] + extra, 'gasUsed': hex(int(block['gasUsed'], 16) + gas)}


def _log_matches(lg, f):
    n = int(lg['blockNumber'], 16)
    if f.get('blockHash'):
        if lg['blockHash'] != f['blockHash']:
            return False
    else:
        tag = lambda t, d: d if t in (None, 'latest', 'pending', 'safe', 'finalized') else 0 if t == 'earliest' else int(t, 16)
        if not tag(f.get('fromBlock'), n) <= n <= tag(f.get('toBlock'), n):
            return False
    addr = f.get('address')
    if addr and lg['address'].lower() not in ([a.lower() for a in addr] if isinstance(addr, list) else [addr.lower()]):
        return False
    for want, got in zip(f.get('topics') or [], lg['topics']):
        if want is not None and got not in (want if isinstance(want, list) else [want]):
            return False
    return len(f.get('topics') or []) <= len(lg['topics'])


def dispatch(request, journal):
    """journal(raw_tx, local_response) records each submission; it is chain.py's append-only log."""
    if not isinstance(request, dict):
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid Request'}}
    ident, method, params = request.get('id'), request.get('method'), request.get('params', [])
    response = {'jsonrpc': '2.0', 'id': ident}
    if not isinstance(params, list):
        return {**response, 'error': {'code': -32602, 'message': 'Invalid params'}}
    if method == 'eth_sendRawTransaction':
        with LOCK:
            r = loc(method, params)
            journal(params[0] if params else None, r)
        if r.get('result'):
            raw_by_hash[r['result']] = params[0]
        return {**r, 'id': ident}
    if method == 'eth_accounts':
        return {**response, 'result': []}
    if method not in READ_UP:
        return {**response, 'error': NOT_FOUND}
    if method in ('eth_getTransactionByHash', 'eth_getTransactionReceipt') and params:
        h = str(params[0]).lower()
        if h in served:
            return {**response, 'result': served[h]['tx' if method == 'eth_getTransactionByHash' else 'receipt']}
        if h in raw_by_hash:  # submitted, not yet in a block
            return {**loc(method, params), 'id': ident}
    if method in STATE_METHODS and (_mentions_overlay(params) or
                                    (method in ('eth_call', 'eth_estimateGas', 'eth_createAccessList')
                                     and params and isinstance(params[0], dict) and not params[0].get('to'))):
        return {**loc(method, _local_tag(params)), 'id': ident}
    r = up(method, params)
    if 'result' not in r:
        return {**r, 'id': ident}
    res = r['result']
    if method in ('eth_getBlockByNumber', 'eth_getBlockByHash'):
        res = _inject_block(res, len(params) > 1 and bool(params[1]))
    elif method == 'eth_getBlockReceipts' and res:
        mine = up_txs.get(int(res[0]['blockNumber'], 16), []) if res else []
        res = res + [served[h]['receipt'] for h in mine]
    elif method in ('eth_getBlockTransactionCountByNumber', 'eth_getBlockTransactionCountByHash') and res:
        b = up('eth_getBlockByNumber' if method.endswith('Number') else 'eth_getBlockByHash', [params[0], False]).get('result')
        if b:
            res = hex(int(res, 16) + len(up_txs.get(int(b['number'], 16), [])))
    elif method == 'eth_getLogs' and params and isinstance(params[0], dict) and isinstance(res, list):
        ours = [lg for s in served.values() for lg in s['receipt']['logs'] if _log_matches(lg, params[0])]
        res = res + ours
    return {**response, 'result': res}
