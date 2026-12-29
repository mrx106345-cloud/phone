#!/usr/bin/env python3
"""pryonx Licence Generator for PhoneBot ONLY. SELLER ONLY - NEVER package this.

- NOT shipped in PhoneBot.exe / PhoneBot-Setup / dist / .git / .dockerignore.
- `keygen/license_priv.pem` (Ed25519 PRIVATE) lives ONLY here, never in the product.
- `license_pub.pem` (PUBLIC) is embedded in call_agent/vendor for verification.
- `python keygen/keygen.py --init`                 # create keypair
- `python keygen/keygen.py --machine-id`           # print local machine id (hashed; no raw MachineGuid/serial)
- `python keygen/keygen.py --machine <id> --days 30 --tier standard --features inbound_only,ai_receptionist,sms ...`
- `python keygen/keygen.py --machine <id> --days 30 --inbound-only --ai-receptionist`
- `python keygen/keygen.py --machine <id> --months 12` / `--years 1` / `--not-before ...` / `--revoke`
Outputs a PHONE-... key. No secrets printed except `--machine-id`.
"""
import os
import sys
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import license as lic  # canonical verifier/signer

KEYDIR = HERE
PRIV = os.path.join(KEYDIR, "license_priv.pem")
PUB = os.path.join(KEYDIR, "license_pub.pem")
PRODUCT_VENDOR_PUB = os.path.join(ROOT, "vendor", "license_pub.pem")

ALL_FEATURES = list(lic.FEATURES)


def init_keypair():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    os.makedirs(KEYDIR, exist_ok=True)
    if os.path.exists(PRIV) and os.path.exists(PUB):
        print("Keypair already exists")
        return
    key = Ed25519PrivateKey.generate()
    with open(PRIV, "wb") as f:
        f.write(key.private_bytes(encoding=serialization.Encoding.PEM,
                                   format=serialization.PrivateFormat.PKCS8,
                                   encryption_algorithm=serialization.NoEncryption()))
    try:
        os.chmod(PRIV, 0o600)
    except Exception:
        pass
    pub_bytes = key.public_key().public_bytes(encoding=serialization.Encoding.PEM,
                                              format=serialization.PublicFormat.SubjectPublicKeyInfo)
    with open(PUB, "wb") as f:
        f.write(pub_bytes)
    # embed PUBLIC key for product verification (never the private key)
    os.makedirs(os.path.dirname(PRODUCT_VENDOR_PUB), exist_ok=True)
    with open(PRODUCT_VENDOR_PUB, "wb") as f:
        f.write(pub_bytes)
    print("Created Ed25519 keypair: keygen/license_priv.pem (PRIVATE, never package) + keygen/license_pub.pem + vendor/license_pub.pem")


def main():
    ap = argparse.ArgumentParser(prog="pryonx-license", description="PhoneBot-only Ed25519 machine-bound licence generator (pryonx).")
    ap.add_argument("--init", action="store_true", help="create Ed25519 keypair")
    ap.add_argument("--machine-id", action="store_true", help="print local machine id (hashed)")
    ap.add_argument("--machine", help="target machine id (from client; hashed id, not raw MachineGuid)")
    ap.add_argument("--days", type=int, default=365, help="valid days (per-day)")
    ap.add_argument("--months", type=int, default=0, help="valid months (per-month)")
    ap.add_argument("--years", type=int, default=0, help="valid years (per-year)")
    ap.add_argument("--not-before", default=None, help="nbf ISO8601 UTC")
    ap.add_argument("--tier", default="standard", help="tier string (start|pro|premium|standard|...)")
    ap.add_argument("--customer", default="", help="customer name")
    ap.add_argument("--kid", default="pryonx1", help="key id for rotation")
    ap.add_argument("--key-id", default=None)
    ap.add_argument("--serial", default=None)
    ap.add_argument("--revoke", action="store_true", help="issue a revoked/invalid key")
    ap.add_argument("--output", default=None, help="write key to file (else print)")
    # FEATURE CHECKBOXES (each dedicated; default off). Use --features a,b,c and/or flags.
    ap.add_argument("--features", default="", help="comma list, e.g. inbound_only,ai_receptionist,sms,campaigns,...")
    ap.add_argument("--all-features", action="store_true", help="enable every checkbox")
    for feat in ALL_FEATURES:
        ap.add_argument("--" + feat.replace("_", "-"), action="store_true", help="checkbox: " + feat)
    args = ap.parse_args()

    if args.init:
        init_keypair(); return
    if args.machine_id:
        print(lic.machine_id()); return
    if not os.path.exists(PRIV):
        ap.error("no keygen/license_priv.pem; run --init first")

    machine = args.machine or lic.machine_id()
    feats = set(f.strip() for f in args.features.split(",") if f.strip())
    if args.all_features:
        feats |= set(ALL_FEATURES)
    for feat in ALL_FEATURES:
        if getattr(args, feat, False):
            feats.add(feat)
    inbound_only = getattr(args, "inbound_only", False) or ("inbound_only" in feats)
    ai_receptionist = getattr(args, "ai_receptionist", False) or ("ai_receptionist" in feats)
    if inbound_only:
        feats.add("inbound_only")
    if ai_receptionist:
        feats.add("ai_receptionist")

    # ensure `_sign` uses our keygen private key (must be set BEFORE signing)
    os.environ["PHONEBOT_KEYGEN_PRIV"] = PRIV
    key = lic.make_license(
        machine=machine, days=args.days, months=args.months, years=args.years,
        tier=args.tier, key_id=args.key_id, customer=args.customer,
        features=sorted(feats), inbound_only=inbound_only, ai_receptionist=ai_receptionist,
        not_before=args.not_before, kid=args.kid, serial=args.serial, revoke=args.revoke,
    )
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(key + "\n")
        print("wrote license key to", args.output)
    else:
        print(key)


if __name__ == "__main__":
    main()
