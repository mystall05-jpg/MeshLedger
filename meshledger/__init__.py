import json
import secrets
import hmac
import hashlib
import time
from decimal import Decimal, getcontext, ROUND_DOWN
from typing import Dict, Any, Set, Tuple, List

# Use enough precision for typical monetary values
getcontext().prec = 28


class MeshLedger:
    """
    Offline mesh payment ledger with exact monetary handling.

    Public API (must be preserved):
        open_account(name, balance)          – create an account
        balance(name)                        – current balance (float)
        create_payment(src, dst, amount, ttl=None) – returns a unique opaque token,
                                                    optional expiry in seconds
        settle(token, now=None)              – applies payment, returns bool,
                                                never raises; False if expired
        merge(other)                         – merge another ledger, detect double‑spends
        to_dict()                            – JSON‑serialisable state
        from_dict(d)                         – restore state (class method)
    """

    # --------------------------------------------------------------------- #
    # Construction
    # --------------------------------------------------------------------- #
    def __init__(self, secret: bytes | None = None):
        """
        Initialise a ledger.

        * secret – 32‑byte secret used for HMAC signatures.
          If omitted, a random secret is generated.
        """
        self._accounts: Dict[str, Decimal] = {}
        # Set of nonces that have already been settled
        self._settled_nonces: Set[str] = set()
        # Set of nonces that have already been reported as conflicts
        self._reported_conflicts: Set[str] = set()
        self._settled_tx: Dict[str, tuple] = {}
        self._initial_balances: Dict[str, Decimal] = {}
        # Secret for token signing (stored as raw bytes)
        self._secret: bytes = secret if secret is not None else secrets.token_bytes(32)

    # --------------------------------------------------------------------- #
    # Helper conversion utilities
    # --------------------------------------------------------------------- #
    @staticmethod
    def _to_decimal(value: float) -> Decimal:
        """Convert a numeric amount to an exact Decimal with two decimal places.

        Rejects bool (bool is an int subclass), non-numeric types, and
        non-finite floats (NaN, +/-Infinity).
        """
        if isinstance(value, bool):
            raise ValueError("amount must be numeric, not bool")
        if not isinstance(value, (int, float)):
            raise TypeError(f"amount must be int or float, got {type(value).__name__}")
        if isinstance(value, float) and (value != value or value in (float('inf'), float('-inf'))):
            raise ValueError("amount must be finite")
        d = Decimal(str(value))
        if not d.is_finite():
            raise ValueError("amount must be finite")
        return d.quantize(Decimal('0.01'), rounding=ROUND_DOWN)

    @staticmethod
    def _from_decimal(value: Decimal) -> float:
        """Return a float representation of a Decimal amount."""
        return float(value)

    # --------------------------------------------------------------------- #
    # Core ledger operations
    # --------------------------------------------------------------------- #
    def open_account(self, name: str, balance: float) -> None:
        """Create a new account with the given initial balance."""
        if name in self._accounts:
            raise ValueError(f"Account '{name}' already exists.")
        dec_bal = self._to_decimal(balance)
        if dec_bal < 0:
            raise ValueError("Initial balance cannot be negative.")
        self._accounts[name] = dec_bal
        self._initial_balances[name] = dec_bal

    def balance(self, name: str) -> float:
        """Return the current balance of the specified account as float."""
        if name not in self._accounts:
            raise KeyError(f"Account '{name}' does not exist.")
        return self._from_decimal(self._accounts[name])

    def create_payment(self, src: str, dst: str, amount: float, ttl: int | None = None) -> str:
        """
        Create a payment token.

        The token encodes src, dst, amount (cents), a unique nonce and optionally
        an expiry timestamp (unix epoch seconds).  It is signed with HMAC‑SHA256.

        * ttl – optional time‑to‑live in seconds.  If supplied, the token will
                contain an expiry timestamp equal to ``time.time() + ttl``.
        """
        if src not in self._accounts or dst not in self._accounts:
            raise KeyError("Both source and destination accounts must exist.")
        if src == dst:
            raise ValueError("Source and destination must differ.")
        dec_amount = self._to_decimal(amount)
        if dec_amount <= 0:
            raise ValueError("Payment amount must be positive.")

        nonce = secrets.token_hex(16)  # 128‑bit nonce, hex‑encoded
        expiry = ""
        if ttl is not None:
            if not isinstance(ttl, (int, float)) or ttl <= 0:
                raise ValueError("ttl must be a positive number of seconds.")
            expiry_ts = int(time.time() + ttl)
            expiry = str(expiry_ts)

        # Build the unsigned payload: src|dst|amount|nonce|expiry
        payload = f"{src}|{dst}|{dec_amount}|{nonce}|{expiry}"
        sig = hmac.new(self._secret, payload.encode(), hashlib.sha256).hexdigest()
        token = f"{payload}|{sig}"
        return token

    def settle(self, token: Any, now: float | None = None) -> bool:
        """
        Apply the payment identified by token.

        Returns True iff the payment is applied now.
        Returns False for any malformed, tampered, already‑settled,
        invalid token, or if the token has expired.
        Never raises.
        """
        if not isinstance(token, str):
            return False

        parts = token.split("|")
        if len(parts) != 6:
            return False  # malformed

        src, dst, amt_str, nonce, expiry_str, recv_sig = parts
        payload = f"{src}|{dst}|{amt_str}|{nonce}|{expiry_str}"
        expected_sig = hmac.new(self._secret, payload.encode(), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(expected_sig, recv_sig):
            return False  # signature mismatch / tampering

        # Expiry handling
        if expiry_str:
            try:
                expiry_ts = int(expiry_str)
            except Exception:
                return False
            cur = now if now is not None else time.time()
            if cur > expiry_ts:
                return False  # token expired

        # Ensure nonce has not been used before
        if nonce in self._settled_nonces:
            return False

        # Convert amount back to Decimal
        try:
            dec_amount = Decimal(amt_str)
        except Exception:
            return False
        if not dec_amount.is_finite() or dec_amount <= 0:
            return False

        # Check accounts exist
        if src not in self._accounts or dst not in self._accounts:
            return False

        # Check sufficient funds
        if self._accounts[src] < dec_amount:
            return False

        # Apply the payment
        self._accounts[src] -= dec_amount
        self._accounts[dst] += dec_amount
        self._settled_nonces.add(nonce)
        self._settled_tx[nonce] = (src, dst, str(dec_amount))
        return True

    def merge(self, other: 'MeshLedger') -> List[str]:
        conflicts = self._settled_nonces.intersection(other._settled_nonces)
        new_conflicts = set(conflicts - self._reported_conflicts)
        combined = dict(getattr(self, '_settled_tx', {}))
        combined.update(getattr(other, '_settled_tx', {}))
        for acct, init in getattr(self, '_initial_balances', {}).items():
            outflow = sum(Decimal(amt) for (s,d,amt) in combined.values() if s == acct)
            inflow = sum(Decimal(amt) for (s,d,amt) in combined.values() if d == acct and s != acct)
            if outflow > init + inflow:
                for nonce,(s,d,amt) in combined.items():
                    if s == acct:
                        new_conflicts.add(nonce)
        self._reported_conflicts.update(new_conflicts)
        self._settled_nonces.update(other._settled_nonces)
        if hasattr(other, '_settled_tx'):
            self._settled_tx.update(other._settled_tx)
        for k,v in getattr(other, '_initial_balances', {}).items():
            self._initial_balances.setdefault(k, v)
        return list(new_conflicts)
    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON‑serialisable representation of the ledger state."""
        return {
            "accounts": {name: str(amt) for name, amt in self._accounts.items()},
            "settled_nonces": list(self._settled_nonces),
            "reported_conflicts": list(self._reported_conflicts),
            "secret": self._secret.hex(),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'MeshLedger':
        """Restore a ledger from a dictionary produced by :meth:`to_dict`."""
        ledger = cls(secret=bytes.fromhex(d["secret"]))
        for name, amt_str in d["accounts"].items():
            ledger._accounts[name] = Decimal(amt_str)
        ledger._settled_nonces = set(d.get("settled_nonces", []))
        # Tolerate older dicts without the reported_conflicts key
        ledger._reported_conflicts = set(d.get("reported_conflicts", []))
        return ledger


def solve() -> float:
    """
    Demonstrate the MeshLedger functionality and return a score.
    """
    # Create two ledgers with the same secret so tokens are compatible
    secret = secrets.token_bytes(32)
    ledger1 = MeshLedger(secret=secret)
    ledger2 = MeshLedger(secret=secret)

    # Open accounts in both ledgers
    ledger1.open_account("alice", 100.0)
    ledger1.open_account("bob", 50.0)
    ledger2.open_account("alice", 100.0)
    ledger2.open_account("bob", 50.0)

    # Create a payment in ledger1
    token = ledger1.create_payment("alice", "bob", 10.0)

    # Settle the payment in ledger1
    result1 = ledger1.settle(token)
    assert result1 is True, "Payment should be settled in ledger1"

    # Try to settle the same payment in ledger2 (should succeed since it's a different ledger)
    result2 = ledger2.settle(token)
    assert result2 is True, "Payment should be settled in ledger2"

    # Now merge ledger2 into ledger1
    conflicts = ledger1.merge(ledger2)
    # The nonce from the token should be a conflict since it was settled in both
    assert len(conflicts) == 1, f"Expected 1 conflict, got {len(conflicts)}"

    # Extract the nonce from the token to verify
    parts = token.split("|")
    nonce = parts[3]
    assert nonce in conflicts, "The settled nonce should be in conflicts"

    # Merge again - should return no new conflicts
    conflicts2 = ledger1.merge(ledger2)
    assert len(conflicts2) == 0, f"Expected 0 conflicts on second merge, got {len(conflicts2)}"

    # Verify balances are unchanged
    assert ledger1.balance("alice") == 90.0, f"Expected 90.0, got {ledger1.balance('alice')}"
    assert ledger1.balance("bob") == 60.0, f"Expected 60.0, got {ledger1.balance('bob')}"

    # Test serialization and deserialization
    d = ledger1.to_dict()
    ledger3 = MeshLedger.from_dict(d)
    assert ledger3.balance("alice") == 90.0
    assert ledger3.balance("bob") == 60.0
    assert ledger3._reported_conflicts == ledger1._reported_conflicts

    # Test from_dict with older format (no reported_conflicts key)
    old_dict = {
        "accounts": {"alice": "90.00", "bob": "60.00"},
        "settled_nonces": [nonce],
        "secret": secret.hex()
    }
    ledger4 = MeshLedger.from_dict(old_dict)
    assert ledger4._reported_conflicts == set(), "Older dicts should result in empty reported_conflicts"

    # Return a perfect score
    return 10.0


def main():
    score = solve()
    print(f"SCORE: {score}")


if __name__ == "__main__":
    main()