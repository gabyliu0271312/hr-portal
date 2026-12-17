#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || ! $1 =~ ^MCP022-[a-zA-Z0-9]{8}$ ]]; then
    printf 'Usage: bash run_phase1.sh MCP022-XXXXXXXX (dedicated WSL2 only)\n' >&2
    exit 2
fi
cd -- "$(dirname -- "$0")"
files=(sandbox.py phase1_checks.py pyproject.toml)
for file in "${files[@]}"; do
    [[ -f $file && ! -L $file ]] || exit 2
done

tar -cf - "${files[@]}" | MSYS2_ARG_CONV_EXCL='*' WSLENV='' wsl.exe -d "$1" -u root --cd / \
    --exec /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin \
    unshare --net --ipc --mount --pid --fork --kill-child --mount-proc /bin/sh -ec '
    test ! -d /mnt/c/Windows
    test ! -e /proc/sys/fs/binfmt_misc/WSLInterop
    test -d /opt/verification/linux-portal
    test "$(id -u postgres)" = 999
    mount --make-rprivate /
    mount -t tmpfs tmpfs /tmp
    r=/tmp/phase1
    mkdir "$r"
    mount --bind / "$r"
    mount -o remount,bind,ro "$r"
    mount -t tmpfs tmpfs "$r/dev"
    mkdir "$r/dev/shm"
    mount -t tmpfs -o size=512m,nodev,nosuid,noexec tmpfs "$r/dev/shm"
    for name in null zero random urandom; do
        touch "$r/dev/$name"
        mount --bind "/dev/$name" "$r/dev/$name"
    done
    mount -t proc -o nosuid,nodev,noexec proc "$r/proc"
    mount -t tmpfs -o nodev,nosuid,noexec tmpfs "$r/tmp"
    python3 -I -B -c "import fcntl,socket,struct; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); fcntl.ioctl(s,0x8914,struct.pack(\"16sH14x\",b\"lo\",1))"
    exec chroot "$r" /usr/bin/setpriv --reuid=999 --regid=999 --clear-groups \
        --no-new-privs --bounding-set=-all /usr/bin/env -i HOME=/tmp LANG=C.UTF-8 \
        PATH=/opt/verification/node/package/bin:/usr/local/bin:/usr/bin:/bin \
        MCP_TEST_SANDBOX=022-synthetic DO_NOT_TRACK=1 NO_UPDATE_NOTIFIER=1 \
        /bin/sh -ec "cd /tmp; tar -xf - --no-same-owner; exec timeout 120 python3 -I -B -u phase1_checks.py"
'
