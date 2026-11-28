#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Permission Lock: compare a declared permission manifest with deployed contracts.

Read-only. Needs no private key. Exit codes: 0 all checks match, 1 mismatch or
unverifiable, 2 bad manifest or RPC failure.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

OWNER = "0x8da5cb5b"              # owner()
HAS_ROLE = "0x91d14854"           # hasRole(bytes32,address)
MEMBER_COUNT = "0xca15c873"       # getRoleMemberCount(bytes32)
MEMBER = "0x9010d07c"             # getRoleMember(bytes32,uint256)
ROLE_GRANTED = "0x2f8788117e7eff1d82e926ec794901d17c78024a50270940304540a733656f0d"
SLOTS = {  # EIP-1967
    "proxy_admin": "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103",
    "implementation": "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc",
}
MAX_MEMBERS = 1000


class ManifestError(Exception):
    pass


class RpcFailure(Exception):
    """The node could not be reached or sent an unusable reply."""


class CallError(Exception):
    """The node answered with an error, for example a revert."""


class Rpc:
    def __init__(self, url, timeout=30):
        self.url, self.timeout, self.n = url, timeout, 0

    def __call__(self, method, params):
        self.n += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        try:
            req = urllib.request.Request(self.url, body.encode(),
                                         {"Content-Type": "application/json", "User-Agent": "permlock"})
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                reply = json.load(res)
        except Exception as e:  # never echo the URL: it may contain an API key
            raise RpcFailure(f"{method} failed ({type(e).__name__})") from None
        if not isinstance(reply, dict):
            raise RpcFailure(f"{method}: unexpected reply")
        if "error" in reply:
            err = reply["error"]
            raise CallError(str(err.get("message", err) if isinstance(err, dict) else err))
        if "result" not in reply:
            raise RpcFailure(f"{method}: reply has no result")
        return reply["result"]


def _address(value, where):
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        raise ManifestError(f"{where}: not an address")
    return value.lower()


def _keys(obj, allowed, required, where):
    if not isinstance(obj, dict):
        raise ManifestError(f"{where}: must be an object")
    extra, missing = set(obj) - allowed, required - set(obj)
    if extra:
        raise ManifestError(f"{where}: unknown key(s) {sorted(extra)}")
    if missing:
        raise ManifestError(f"{where}: missing key(s) {sorted(missing)}")


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ManifestError("manifest has a duplicate key")
    return dict(pairs)


def load_manifest(text):
    """Parse strictly: a typo must stop the run, never silently skip a check."""
    try:
        m = json.loads(text, object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError as e:
        raise ManifestError(f"invalid JSON: {e}") from None
    _keys(m, {"chain_id", "contracts"}, {"chain_id", "contracts"}, "manifest")
    if type(m["chain_id"]) is not int:
        raise ManifestError("chain_id: must be a number")
    if not isinstance(m["contracts"], dict) or not m["contracts"]:
        raise ManifestError("contracts: must list at least one contract")
    checks = {"owner", "proxy_admin", "implementation", "roles"}
    for name, c in m["contracts"].items():
        _keys(c, checks | {"address"}, {"address"}, name)
        c["address"] = _address(c["address"], f"{name}.address")
        if not checks & set(c):
            raise ManifestError(f"{name}: nothing to check")
        for key in ("owner", "proxy_admin", "implementation"):
            if key in c:
                c[key] = _address(c[key], f"{name}.{key}")
        if "roles" in c:
            if not isinstance(c["roles"], dict) or not c["roles"]:
                raise ManifestError(f"{name}.roles: must list at least one role")
            for rname, r in c["roles"].items():
                where = f"{name}.roles.{rname}"
                _keys(r, {"id", "holders", "from_block"}, {"id", "holders"}, where)
                if not isinstance(r["id"], str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", r["id"]):
                    raise ManifestError(f"{where}.id: must be 32 bytes of hex")
                if not isinstance(r["holders"], list):
                    raise ManifestError(f"{where}.holders: must be a list")
                r["holders"] = [_address(h, where) for h in r["holders"]]
                if type(r.get("from_block", 0)) is not int or r.get("from_block", 0) < 0:
                    raise ManifestError(f"{where}.from_block: must be zero or more")
    return m


def _word(data):
    if not isinstance(data, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", data):
        raise CallError("expected a 32-byte value (is the function missing?)")
    return int(data, 16)


def _as_address(data):
    value = _word(data)
    if value >> 160:
        raise CallError("value is not an address")
    return f"0x{value:040x}"


class Checker:
    def __init__(self, rpc, block):
        self.rpc, self.block = rpc, block
        self.results = []  # (status, label, detail)

    def add(self, status, label, detail):
        self.results.append((status, label, detail))

    def call(self, to, data):
        return self.rpc("eth_call", [{"to": to, "data": data}, self.block])

    def equal(self, label, expected, read):
        try:
            actual = read()
        except CallError as e:
            return self.add("UNKNOWN", label, str(e))
        if actual == expected:
            self.add("OK", label, actual)
        else:
            self.add("MISMATCH", label, f"expected {expected}, found {actual}")

    def has_role(self, address, role, who):
        value = _word(self.call(address, HAS_ROLE + role[2:] + who[2:].rjust(64, "0")))
        if value not in (0, 1):
            raise CallError("hasRole did not return true or false")
        return value == 1

    def enumerate_members(self, address, role):
        count = _word(self.call(address, MEMBER_COUNT + role[2:]))
        if count > MAX_MEMBERS:
            raise CallError(f"{count} members is more than the limit of {MAX_MEMBERS}")
        return {_as_address(self.call(address, MEMBER + role[2:] + f"{i:064x}")) for i in range(count)}

    def granted_in_events(self, address, role, from_block):
        # A start block after deployment would hide older grants, so prove there was
        # no code just before it. Old blocks may need an archive node.
        if from_block > 0:
            before = self.rpc("eth_getCode", [address, hex(from_block - 1)])
            if before not in ("0x", "0x0"):
                raise CallError(f"from_block {from_block} is after the contract was deployed")
        logs = self.rpc("eth_getLogs", [{"address": address, "topics": [ROLE_GRANTED, role],
                                         "fromBlock": hex(from_block), "toBlock": self.block}])
        if not isinstance(logs, list):
            raise CallError("event query returned no list")
        try:
            return {_as_address(log["topics"][2]) for log in logs}
        except (KeyError, IndexError, TypeError):
            raise CallError("unexpected event format") from None

    def role(self, label, address, spec):
        role, expected = spec["id"].lower(), set(spec["holders"])
        try:
            held = {h: self.has_role(address, role, h) for h in expected}
        except CallError as e:
            return self.add("UNKNOWN", label, str(e))
        problems = [f"missing {h}" for h in sorted(expected) if not held[h]]
        unknown = None
        try:
            members, source = self.enumerate_members(address, role), "enumerated on chain"
        except CallError:
            try:
                candidates = self.granted_in_events(address, role, spec.get("from_block", 0))
                members = {c for c in candidates if self.has_role(address, role, c)}
                source = f"from RoleGranted events since block {spec.get('from_block', 0)}"
                # An expected holder with no grant event means the history is incomplete.
                if any(held[h] and h not in candidates for h in expected):
                    unknown = "event history is incomplete: a current holder has no grant event"
            except CallError as e:
                members, source, unknown = set(), "", f"cannot list other holders: {e}"
        problems += [f"unexpected {h}" for h in sorted(members - expected)]
        if problems:
            self.add("MISMATCH", label, "; ".join(problems))
        if unknown:
            self.add("UNKNOWN", label, unknown)
        if not problems and not unknown:
            self.add("OK", label, f"{len(expected)} holder(s), {source}")

    def contract(self, name, spec):
        address = spec["address"]
        try:
            code = self.rpc("eth_getCode", [address, self.block])
        except CallError as e:
            return self.add("UNKNOWN", name, str(e))
        if code in ("0x", "0x0", "", None):
            return self.add("MISMATCH", name, f"no contract code at {address}")
        if "owner" in spec:
            self.equal(f"{name}.owner", spec["owner"], lambda: _as_address(self.call(address, OWNER)))
        for key, slot in SLOTS.items():
            if key in spec:
                self.equal(f"{name}.{key}", spec[key], lambda: _as_address(
                    self.rpc("eth_getStorageAt", [address, slot, self.block])))
        for rname, r in spec.get("roles", {}).items():
            self.role(f"{name}.roles.{rname}", address, r)


def run(manifest, rpc, block=None):
    try:
        chain = int(rpc("eth_chainId", []), 16)
        if chain != manifest["chain_id"]:
            raise RpcFailure(f"wrong chain: manifest says {manifest['chain_id']}, node says {chain}")
        number = int(rpc("eth_blockNumber", []), 16) if block is None else block
    except (CallError, TypeError, ValueError) as e:
        raise RpcFailure(f"cannot read chain or block: {e}") from None
    checker = Checker(rpc, hex(number))
    for name, spec in manifest["contracts"].items():
        checker.contract(name, spec)
    return chain, number, checker.results


def main(argv=None):
    ap = argparse.ArgumentParser(prog="permlock", description=__doc__.splitlines()[0])
    ap.add_argument("manifest")
    ap.add_argument("--rpc", help="node URL (default: PERMLOCK_RPC_URL)")
    ap.add_argument("--block", type=int, help="block number (default: latest)")
    args = ap.parse_args(argv)
    url = args.rpc or os.environ.get("PERMLOCK_RPC_URL")
    if not url:
        ap.error("set --rpc or PERMLOCK_RPC_URL")
    try:
        with open(args.manifest, encoding="utf-8") as f:
            manifest = load_manifest(f.read())
        chain, number, results = run(manifest, Rpc(url), args.block)
    except (OSError, ManifestError, RpcFailure) as e:
        print(f"ERROR  {e}", file=sys.stderr)
        return 2
    print(f"chain {chain}, block {number}")
    for status, label, detail in results:
        # ascii() the detail: node error text is untrusted and may hold control characters
        print(f"{status:<9}{ascii(label)[1:-1]}: {ascii(detail)[1:-1]}")
    bad = sum(r[0] != "OK" for r in results)
    print(f"\n{bad} problem(s)." if bad else "\nDeclared checks match. This does not mean the contracts are safe.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
