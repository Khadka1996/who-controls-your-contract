# Who controls your smart contract?

Five permission changes you can run on your own computer, how to notice each one, and two proofs
of what can go wrong.

> Teaching examples. **Never deploy these contracts.** Passing checks do not make a contract safe.

This is educational material for software developers. It does not promote buying, holding or
trading any cryptocurrency.

## Run it

Needs Docker, git, Python 3.9 or newer and an internet connection for the first run.

```bash
./run.sh
```

The first run downloads Docker images, a compiler and OpenZeppelin Contracts 5.5.0.
No private keys or real funds are used. Chain examples run on a temporary local chain.

## Part 1: what the code allows

[Slither](https://github.com/crytic/slither)'s `vars-and-auth` output lists, per function, the
conditions placed on `msg.sender`. We compare it before and after a change.

### Case 1: a function loses its owner check

```diff
- function setFee(uint256 f) external onlyOwner { fee = f; }
+ function setFee(uint256 f) external { fee = f; }
```

Anyone can now set the fee. The condition list for `setFee` becomes empty.

### Case 2: a check is weakened but keeps its name

```diff
- require(isAdmin[msg.sender] || msg.sender == owner); _;
+ require(isAdmin[msg.sender] || msg.sender == owner || tx.origin == owner); _;
```

`pause` still says `onlyAdmin`. Now any contract the owner calls can pass the check by calling
`pause` in the same transaction (see proof 1). Comparing the condition text shows it; comparing
names would not.

## Part 2: who holds control now

Code can look correct while the deployment is not. These cases use `permlock.py`, a small
**early prototype** included here, to compare expected values with chain state.

| Case | What happens | What is compared |
|---|---|---|
| 3 | The constructor grants a second admin | Role holders, found through `RoleGranted` events |
| 4 | Ownership is transferred | `owner()` |
| 5 | A proxy is upgraded | EIP-1967 implementation and admin slots |

## Proof 1: being human does not protect an owner

Someone else deploys a contract with a harmless-looking `claim()` function. The owner calls it, and
it calls `pause()` on the vault.

| Vault checks | Result |
|---|---|
| `msg.sender == owner \|\| tx.origin == owner` | Paused: the owner started the transaction |
| `msg.sender == owner` | Rejected: the direct caller is the gift contract |

Use `msg.sender` for authorization.

## Proof 2: a passing check can still miss an admin

A contract sets a second admin **without** emitting `RoleGranted`. It offers no way to list role
holders, so the check only learns about the listed admin and reports `OK`. Asking `hasRole` about
the other account returns `true`.

An `OK` means the declared checks matched what the tool could discover, not that nobody else has
control. Review how a contract assigns roles. If you find an admin that should not be there, confirm
it, have an authorized admin remove it, run the checks again and investigate how it was added.

## Try it yourself

1. Edit `source/case2/Vault.sol` with a different weakening. Does the comparison show it?
2. Predict what case 3 reports if the extra admin is also in your expected list.
3. Name one change none of these methods would notice.

Editing an example makes the script report that it differs from the guide. That is expected.

## Limits

- Small examples; results may differ on real projects.
- A changed condition needs a person to judge whether it matters.
- Part 1 reads only `msg.sender` conditions as Slither reports them. Other checks may be missed.
- Part 2 checks only what you declare. Holders set without standard events can be missed.
- It trusts the node. It does not examine multisig signers, timelocks or beacon proxies.
- Other tools cover more than the prototype does. This guide is not a tool ranking or an audit.

## License

[MIT](LICENSE) for this guide's code. Slither, Foundry and OpenZeppelin have their own licenses
and are downloaded, not included. Built with AI assistance.
