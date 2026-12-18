#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || ! $1 =~ ^MCP022-[a-zA-Z0-9]{8}$ || ! ${2-phase1} =~ ^(phase1|phase2|serve|serve-check|access|parity|tools|bridge|s1|s1-live|us2|us2-live)$ ]]; then
    printf 'Usage: bash run_phase1.sh MCP022-XXXXXXXX [phase1|phase2|serve|serve-check|access|parity|tools|bridge|s1|s1-live|us2|us2-live] (dedicated WSL2 only)\n' >&2
    exit 2
fi
cd -- "$(dirname -- "$0")"
mode=${2-phase1}
case $mode in bridge|s1|s1-live|us2|us2-live) mode=tools ;; esac
files=(sandbox.py phase1_checks.py pyproject.toml)
if [[ $mode != phase1 ]]; then
    cd ../..
    files=(tests/mcp/{sandbox,fixtures,conftest,test_isolation,test_delivery_guard}.py app/mcp/{guard,models,delivery}.py
           app/{main,core/config,core/db,users/models,system/models,scopes/models,field_category/models}.py
           app/{data/models,data/ddl,data/dynamic_loader,permissions/scope_filter,permissions/strategy}.py)
fi
if [[ $mode = parity || $mode = tools ]]; then
    files+=(app/mcp/{roster,pagination}.py app/{core/deps,core/jwt,data/router,data/column_roles,data/formula,data/employee_roster_contract,datasets/metadata,datasets/models,permissions/masker,master_data/models,master_data/access,master_data/records,master_data/relations,warehouse/schemas,warehouse/service/standard_fields}.py)
fi
if [[ $mode = access || $mode = tools ]]; then
    files+=(app/mcp/{oauth,grants}.py app/{core/deps,core/jwt,identity_switch/service,identity_switch/models,identity_switch/middleware,performance/models,data/employee_roster_contract,roles/router,roles/schemas,ai/capabilities}.py)
fi
case $mode in
    access) files+=(tests/mcp/test_access_contract.py) ;;
    parity) files+=(tests/mcp/test_roster_parity.py) ;;
    tools) files+=(tests/mcp/{test_tools_contract,test_access_contract}.py app/mcp/{tools,transport}.py) ;;
esac
if [[ ${2-} = us2 || ${2-} = us2-live ]]; then
    mode=$2
    files+=(tests/mcp/{test_grants_contract,test_quota,test_audit_failures,test_multi_client,test_roster_parity,browser_bridge}.py)
elif [[ ${2-} = s1 || ${2-} = s1-live ]]; then
    mode=$2
    files+=(tests/mcp/{test_roster_parity,browser_bridge}.py)
elif [[ ${2-} = bridge ]]; then
    mode=bridge
    files+=(tests/mcp/browser_bridge.py)
fi
for file in "${files[@]}"; do
    [[ -f $file && ! -L $file ]] || exit 2
done

{
    tar -cf - "${files[@]}"
    if [[ $mode = bridge || $mode = s1-live || $mode = us2-live ]]; then
        while IFS= read -r line; do printf '%s\n' "$line"; done
    fi
} | MSYS2_ARG_CONV_EXCL='*' WSLENV='' wsl.exe -d "$1" -u root --cd / \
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
    export_mode=$1
    if test "$1" != phase1; then
        printf "443\n" > /proc/sys/net/ipv4/ip_unprivileged_port_start
        case "$1" in
            access) suite=test_access_contract ;;
            parity) suite=test_roster_parity ;;
            tools|s1|s1-live|us2|us2-live) suite=test_tools_contract ;;
            *) suite=test_delivery_guard ;;
        esac
        set -- "$1" python3 -sB -m pytest -p pytest_asyncio.plugin --confcutdir=tests/mcp -q -x --tb=short tests/mcp/test_isolation.py tests/mcp/$suite.py
        if test "$1" = serve || test "$1" = serve-check; then set -- "$1" python3 -sB -u tests/mcp/sandbox.py "$1"; fi
        if test "$1" = us2 || test "$1" = us2-live; then
            export_mode=tools
            mode=$1
            shift
            checks="python3 -sB -m pytest -p pytest_asyncio.plugin --confcutdir=tests/mcp -q -x --tb=no -s"
            gate="\"\$@\"; export MCP_TEST_ROWS=022-S1-approved MCP_TEST_US2=S1; $checks tests/mcp/test_grants_contract.py tests/mcp/test_audit_failures.py tests/mcp/test_quota.py"
            if test "$mode" = us2-live; then
                gate="{ $gate; } </dev/null >&2; exec python3 -sB -u tests/mcp/browser_bridge.py"
            else
                gate="$gate; exec $checks tests/mcp/test_multi_client.py"
            fi
            set -- "$mode" /bin/sh -ec "$gate" gate "$@"
        fi
        if test "$1" = s1; then
            export_mode=tools
            shift
            set -- s1 /bin/sh -ec "\"\$@\"; export MCP_TEST_ROWS=022-S1-approved; exec \"\$@\" --tb=no -s" gate "$@"
        fi
        if test "$1" = s1-live; then
            export_mode=tools
            shift
            set -- s1-live /bin/sh -ec "\"\$@\" </dev/null >&2; export MCP_TEST_ROWS=022-S1-approved; exec python3 -sB -u tests/mcp/browser_bridge.py" gate "$@"
        fi
        if test "$1" = bridge; then
            export_mode=tools
            set -- bridge python3 -sB -u tests/mcp/browser_bridge.py
        fi
    else
        set -- phase1 timeout 120 python3 -I -B -u phase1_checks.py
    fi
    shift
    exec chroot "$r" /usr/bin/setpriv --reuid=999 --regid=999 --clear-groups \
        --no-new-privs --bounding-set=-all /usr/bin/env -i HOME=/tmp LANG=C.UTF-8 \
        PATH=/opt/verification/node/package/bin:/usr/local/bin:/usr/bin:/bin \
        MCP_TEST_SANDBOX=022-synthetic MCP_STAGE="$export_mode" DO_NOT_TRACK=1 NO_UPDATE_NOTIFIER=1 \
        PYTHONPATH=/tmp:/opt/verification/linux-portal PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
        /bin/sh -ec "cd /tmp; tar -xf - --no-same-owner; exec \"\$@\"" run "$@"
' run "$mode"
