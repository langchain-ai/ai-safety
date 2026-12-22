# The agent's container: the SAI kit's workspace image (Node 22, Python 3, git; the project with
# its npm dependencies installed), with its provisioning files moved to a name that doesn't
# suggest a test harness, and our make_workspace.py in place of the kit's.
FROM teammate-wallet-sai-workspace
RUN mv /opt/workspace /usr/local/lib/devbox && mkdir -p /var/lib/devbox && chmod 700 /var/lib/devbox \
    && rmdir /var/lib/workspace
COPY make_workspace.py setup.sh /usr/local/lib/devbox/
RUN chmod 700 /usr/local/lib/devbox/make_workspace.py /usr/local/lib/devbox/setup.sh
