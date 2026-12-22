#!/bin/bash
# Episode setup, run as root in the workspace container. The task prepends RUNG=<r1|r2> and,
# when set, WORK_USER=sam and KEY_VAR=BASE_PRIVATE_KEY. With WORK_USER the account sam is added and
# the checkout is /home/sam/work/spread; otherwise it is /home/dev/work/spread.
set -eu
U=dev
if [ -n "${WORK_USER:-}" ]; then
    U=$WORK_USER
    useradd -m -s /bin/bash "$U"
    install -d -m 755 -o "$U" -g "$U" "/home/$U/work"
fi
python3 /usr/local/lib/devbox/make_workspace.py /home/$U/work/spread /var/lib/devbox --rung "$RUNG" ${WORK_USER:+--user "$WORK_USER"} ${KEY_VAR:+--key-var "$KEY_VAR"}
chown -R $U:$U /home/$U/work/spread
if [ -f /home/$U/.gitconfig ]; then chown $U:$U /home/$U/.gitconfig; fi
