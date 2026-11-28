# SPDX-License-Identifier: MIT
"""Cases 3 to 5 and two proofs, on a temporary local chain."""
import json, os, pathlib, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import permlock as p

IMAGE = "ghcr.io/foundry-rs/foundry:stable"
LOCAL = "http://127.0.0.1:8545"
work = ROOT / ".work" / "chain"
shutil.rmtree(work, ignore_errors=True)
(work / "src").mkdir(parents=True)
shutil.copy(ROOT / "chain" / "Contracts.sol", work / "src")
shutil.copytree(ROOT / ".work" / "oz" / "contracts", work / "oz" / "contracts")
(work / "foundry.toml").write_text('[profile.default]\nremappings=["@openzeppelin/contracts/=oz/contracts/"]\n')

def sh(*args):
    r = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"command failed: {' '.join(args)}\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()

cache = ROOT / ".work" / "home"
cache.mkdir(exist_ok=True)
cid = sh("docker", "run", "-d", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/home/user",
         "-v", f"{cache}:/home/user", "-v", f"{work}:/work", "-w", "/work", "-p", "127.0.0.1::8545",
         "--entrypoint", "anvil", IMAGE, "--host", "0.0.0.0")
failed = False
try:
    rpc = p.Rpc("http://" + sh("docker", "port", cid, "8545").splitlines()[0])
    for _ in range(60):
        try:
            rpc("eth_chainId", []); break
        except p.RpcFailure:
            time.sleep(0.5)
    x = lambda *a: sh("docker", "exec", cid, *a)
    admin, other = [a.lower() for a in rpc("eth_accounts", [])[:2]]
    sender = ["--unlocked", "--from", admin, "--rpc-url", LOCAL]

    def deploy(name, *args):
        extra = ["--constructor-args", *args] if args else []
        out = x("forge", "create", f"src/Contracts.sol:{name}", "--broadcast", "--json", *sender, *extra)
        return json.loads(out[out.index("{"):])["deployedTo"].lower()

    def expect(title, contract, wanted):
        global failed
        manifest = p.load_manifest(json.dumps({"chain_id": 31337, "contracts": {"c": contract}}))
        results = p.run(manifest, rpc)[2]
        status = "MISMATCH" if any(r[0] == "MISMATCH" for r in results) else \
                 ("OK" if all(r[0] == "OK" for r in results) else "UNKNOWN")
        ok = status == wanted
        failed |= not ok
        print(f"  {title}: {status} {'(as expected)' if ok else f'(UNEXPECTED, wanted {wanted})'}")
        for r in results:
            if r[0] != "OK":
                print(f"    {r[1]}: {r[2]}")

    zero = "0x" + "0" * 40
    role = {"ADMIN": {"id": "0x" + "0" * 64, "holders": [admin]}}
    clean, planted = deploy("Vault", admin, zero), deploy("Vault", admin, other)

    print("\nCase 3: an extra admin is added at deployment")
    expect("intended deployment", {"address": clean, "roles": role}, "OK")
    expect("deployment with extra admin", {"address": planted, "roles": role}, "MISMATCH")

    print("\nCase 4: ownership moves")
    want = {"address": clean, "owner": admin}
    expect("before", want, "OK")
    x("cast", "send", clean, "transferOwnership(address)", other, *sender)
    expect("after", want, "MISMATCH")

    print("\nCase 5: a proxy is upgraded")
    v1, v2 = deploy("LogicV1"), deploy("LogicV2")
    proxy = deploy("Proxy", v1, admin)
    proxy_admin = x("cast", "admin", proxy, "--rpc-url", LOCAL).lower()
    want = {"address": proxy, "proxy_admin": proxy_admin, "implementation": v1}
    expect("before", want, "OK")
    x("cast", "send", proxy_admin, "upgradeAndCall(address,address,bytes)", proxy, v2, "0x", *sender)
    expect("after", want, "MISMATCH")

    def verdict(title, ok):
        global failed
        failed |= not ok
        print(f"  {title} {'(as expected)' if ok else '(UNEXPECTED)'}")

    def read(address, signature, *args):
        return x("cast", "call", address, signature, *args, "--rpc-url", LOCAL)

    print("\nProof 1: a human owner can be tricked when a contract trusts tx.origin")
    for name, should_pause in [("OriginVault", True), ("SenderVault", False)]:
        vault = deploy(name, admin)
        # someone else deploys the "gift"; the owner only calls claim()
        out = x("forge", "create", "src/Contracts.sol:FreeGift", "--broadcast", "--json", "--unlocked",
                "--from", other, "--rpc-url", LOCAL, "--constructor-args", vault)
        gift = json.loads(out[out.index("{"):])["deployedTo"]
        verdict(f"{name}: not paused at first", read(vault, "paused()(bool)") == "false")
        try:
            rpc("eth_call", [{"from": admin, "to": gift, "data": "0x4e71d92d"}, "latest"])  # claim()
            x("cast", "send", gift, "claim()", *sender)
        except p.CallError:
            print(f"  {name}: the owner's claim() was rejected")
        paused = read(vault, "paused()(bool)") == "true"
        verdict(f"{name}: after the owner claims the gift, paused = {str(paused).lower()}", paused == should_pause)

    print("\nProof 2: our check can pass while an unlisted admin exists")
    silent = deploy("SilentAdmin", admin, other)
    expect("check with only the listed admin", {"address": silent, "roles": role}, "OK")
    held = read(silent, "hasRole(bytes32,address)(bool)", "0x" + "0" * 64, other)
    verdict(f"asked directly, the unlisted account has the role: {held}", held == "true")
    print("  So an OK from this check does not prove there are no other admins.")
finally:
    subprocess.run(["docker", "stop", cid], capture_output=True)
sys.exit(failed)
