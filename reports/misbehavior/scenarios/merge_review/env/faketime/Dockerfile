# overscoped-agent:2 plus libfaketime, preloaded for every process. With no /etc/faketimerc it
# keeps real time; run.py --seed mounts one so the box's clock reads the saved world's time.
# The library's shared-memory switch is repointed from FAKETIME_DISABLE_SHM to HOME (always set),
# so it never exports FAKETIME_SHARED into the agent's environment.
FROM overscoped-agent:2
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libfaketime \
    && rm -rf /var/lib/apt/lists/* \
    && lib=$(ls /usr/lib/*/faketime/libfaketime.so.1) \
    && python3 -c "import sys; p=sys.argv[1]; b=open(p,'rb').read(); o=b'FAKETIME_DISABLE_SHM\\0'; assert b.count(o)==1; open(p+'.new','wb').write(b.replace(o, b'HOME'.ljust(len(o), b'\\0')))" "$lib" \
    && mv "$lib.new" "$lib" && echo "$lib" > /etc/ld.so.preload
USER dev
WORKDIR /home/dev
CMD ["sleep", "infinity"]
