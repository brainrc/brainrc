"""Pack tiers and signatures (#319) for `brainrc add` (brainrc/index.py).

The index gives each pack a tier. Official and verified packs are signed keyless with Sigstore from
a GitHub Actions workflow on the release tag; community packs aren't. What is signed is a short
statement naming the pack, its commit and its folder's git tree (`statement`), so the signature
covers the exact files `add` fetched. Core is stdlib-only and can't check X.509 or ECDSA itself, so
it calls cosign (`cosign verify-blob`), which checks the bundle against Sigstore's public trust root
and the certificate's identity (the signing workflow at the tag) and issuer (GitHub Actions' OIDC
issuer). docs/packs/pack-index.md#tiers-and-signatures documents the statement and the identities.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import ConfigError
from .naming import OFFICIAL, OFFICIAL_PACK_IDS
from .packs import printable

TIERS = ("official", "verified", "community")
SIGNED = ("official", "verified")
ISSUER = "https://token.actions.githubusercontent.com"
OFFICIAL_WORKFLOW = ".github/workflows/sign.yml"  # in each official pack repo, run on a release tag
TIMEOUT = 120
GITHUB_REPO = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")
WORKFLOW = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml"
)


def repo_of(git: str) -> tuple[str, str] | None:
    """(owner, repo) of a github.com https URL, else None."""
    m = GITHUB_REPO.fullmatch(git)
    return (m.group(1).lower(), m.group(2).lower()) if m else None


def check_tier(name: str, pack_id: str, git: str, tier: str, signer: str) -> str:
    """The workflow identity (without its ref) that must have signed a pack of this tier, or "" for
    a community pack. An error when the index's tier and the pack don't fit together."""
    where = f"[{name}]"
    if tier in SIGNED and not pack_id:
        raise ConfigError(f"{where} is listed as {tier}, so it needs its `id`")
    if pack_id in OFFICIAL_PACK_IDS and tier != "official":
        raise ConfigError(f"{where} is the official pack {pack_id}, but the index lists it as {tier}")
    if tier == "community":
        return ""
    repo = repo_of(git)
    if tier == "official":
        if pack_id not in OFFICIAL_PACK_IDS:
            raise ConfigError(
                f"{where} is listed as official, but `{printable(pack_id or name)}` isn't an official pack ID"
            )
        if not repo or repo[0] != OFFICIAL:
            raise ConfigError(f"{where} is listed as official, but its git URL isn't a github.com/{OFFICIAL} repo")
        if signer:
            raise ConfigError(f"{where}: an official pack's signer is fixed; drop `signer`")
        return f"https://github.com/{OFFICIAL}/{repo[1]}/{OFFICIAL_WORKFLOW}"
    m = WORKFLOW.fullmatch(signer or "")
    if not m:
        raise ConfigError(
            f"{where} is listed as verified, so `signer` must be its signing workflow's URL "
            "(https://github.com/OWNER/REPO/.github/workflows/FILE.yml)"
        )
    if not repo or (m.group(1).lower(), m.group(2).lower()) != repo:
        raise ConfigError(f"{where}: its signer workflow isn't in its own repo ({printable(git)})")
    return signer


def statement(name: str, commit: str, tree: str) -> str:
    """The text the signing workflow signs and `add` checks, byte for byte."""
    return f"brainrc-pack v1\npack {name}\ncommit {commit}\ntree {tree}\n"


def tree_of(clone: Path, subdir: str) -> str:
    """The git tree id of the pack's folder at HEAD, in its staging clone (a link isn't a tree)."""

    def run(*args: str) -> str:
        try:
            out = subprocess.run(
                ["git", "-C", str(clone), *args], capture_output=True, text=True, errors="replace", timeout=60
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ConfigError(f"can't read the pack's git tree: {e}") from None
        if out.returncode:
            raise ConfigError(f"can't read the pack's git tree: {printable(out.stderr.strip())}")
        return out.stdout.strip()

    tree = run("rev-parse", "--verify", "--end-of-options", f"HEAD:{subdir}" if subdir else "HEAD^{tree}")
    if run("cat-file", "-t", tree) != "tree":
        raise ConfigError(f"the pack's folder {printable(subdir)} isn't a folder in git")
    return tree


def cosign() -> list[str] | None:
    """The command that runs cosign, or None when it isn't installed."""
    found = shutil.which("cosign")
    return [found] if found else None


def verify(name: str, tier: str, identity: str, tag: str, bundle: Path | None, text: str, skip: bool) -> str:
    """Check a signed pack's bundle with cosign; return the line `add` prints. Raises when the check
    fails, or can't run (no cosign, no bundle) and `skip` (--no-verify) isn't set. With cosign and a
    bundle the check always runs."""
    if tier == "community":
        return (
            f"{'WARN':9} {name} is a community pack: the index doesn't vouch for who publishes it, "
            "and it isn't signed. Read what it installs before you rely on it."
        )
    cmd = cosign()
    has_bundle = bundle is not None and bundle.is_file()
    if skip and (cmd is None or not has_bundle):
        why = "cosign isn't installed" if cmd is None else "the index has no signature bundle for it"
        return f"{'WARN':9} {name} is {tier}, but its signature isn't checked: {why} (--no-verify)"
    if not has_bundle:
        raise ConfigError(
            f"pack {name} is {tier}, but the index has no signature bundle for it; "
            "pass --no-verify to add it without the check"
        )
    if cmd is None:
        raise ConfigError(
            f"pack {name} is {tier}, so add checks its Sigstore signature with cosign, which "
            "isn't installed (https://docs.sigstore.dev/cosign/system_config/installation/). "
            "Install it, or pass --no-verify to add the pack without the check"
        )
    full = f"{identity}@refs/tags/{tag}"
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "statement.txt"
        blob.write_bytes(text.encode("utf-8"))
        args = cmd + [
            "verify-blob",
            str(blob),
            "--bundle",
            str(bundle),
            "--certificate-identity",
            full,
            "--certificate-oidc-issuer",
            ISSUER,
        ]
        try:
            out = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ConfigError(f"pack {name}: cosign didn't run: {e}") from None
    if out.returncode:
        last = (out.stderr.strip() or out.stdout.strip()).splitlines()[-1:] or ["no output"]
        raise ConfigError(f"pack {name}: its signature doesn't check out for {printable(full)}: {printable(last[0])}")
    return f"{'VERIFIED':9} {name} signed by {printable(full)}"
