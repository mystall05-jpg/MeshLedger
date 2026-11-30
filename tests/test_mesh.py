import importlib.util, json, time, pytest
from pathlib import Path

FP = Path.home() / "downloads" / "mesh_final.py"

def load():
    sp = importlib.util.spec_from_file_location("mesh_final", str(FP))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m

@pytest.fixture
def M(): return load()

def mk(M, k=b"k"):
    l = M.MeshLedger(secret=k)
    l.open_account("a", 100); l.open_account("b", 50)
    return l

def test_basic(M):
    l = mk(M); tok = l.create_payment("a","b",10)
    assert l.settle(tok) is True
    assert l.balance("a") == 90 and l.balance("b") == 60

def test_double_settle(M):
    l = mk(M); tok = l.create_payment("a","b",10)
    assert l.settle(tok) is True
    assert l.settle(tok) is False

def test_overdraft(M):
    l = mk(M); tok = l.create_payment("a","b",500)
    assert l.settle(tok) is False
    assert l.balance("a") == 100

def test_bad_amounts(M):
    l = mk(M)
    for amt in (0, -5, "10", float("nan"), float("inf"), True, None):
        try: tok = l.create_payment("a","b",amt)
        except Exception: continue
        try: assert l.settle(tok) is False
        except Exception: pass
    assert l.balance("a") == 100 and l.balance("b") == 50

def test_order_independent(M):
    l = mk(M)
    toks = [l.create_payment("a","b",10) for _ in range(3)]
    for t in reversed(toks): assert l.settle(t) is True
    assert l.balance("a") == 70 and l.balance("b") == 80

def test_forged(M):
    l = mk(M)
    for tok in ("forged","tok-999","",None,12345):
        assert l.settle(tok) is False
    assert l.balance("a") == 100

def test_unknown_account(M):
    l = mk(M)
    try: tok = l.create_payment("a","zzz",5)
    except Exception: return
    assert l.settle(tok) is False
    assert l.balance("a") == 100

def test_self_payment(M):
    l = mk(M)
    try: tok = l.create_payment("a","a",10)
    except Exception: return
    assert l.settle(tok) is False
    assert l.balance("a") == 100

def test_exact_decimal(M):
    l = M.MeshLedger(secret=b"k")
    l.open_account("a", 1); l.open_account("b", 0)
    toks = [l.create_payment("a","b",0.1) for _ in range(10)]
    for t in toks: assert l.settle(t) is True
    assert l.balance("a") == 0 and l.balance("b") == 1
    extra = l.create_payment("a","b",0.1)
    assert l.settle(extra) is False

def test_snapshot_roundtrip(M):
    l = mk(M); t1 = l.create_payment("a","b",10); l.settle(t1)
    t2 = l.create_payment("a","b",20)
    blob = json.loads(json.dumps(l.to_dict()))
    l2 = M.MeshLedger.from_dict(blob)
    assert l2.settle(t1) is False
    assert l2.settle(t2) is True
    assert l2.balance("a") == 70 and l2.balance("b") == 80

def test_stateless_shared_secret(M):
    a = mk(M, b"k1"); b = mk(M, b"k1")
    tok = a.create_payment("a","b",30)
    assert isinstance(tok, str)
    assert b.settle(tok) is True
    assert b.settle(tok) is False

def test_wrong_key_rejected(M):
    a = mk(M, b"k1"); c = mk(M, b"other")
    tok = a.create_payment("a","b",30)
    assert c.settle(tok) is False
    assert c.balance("a") == 100

def test_tamper_rejected(M):
    a = mk(M, b"k1"); b = mk(M, b"k1")
    tok = a.create_payment("a","b",30)
    bad = tok[:-1] + ("0" if tok[-1] != "0" else "1")
    assert b.settle(bad) is False
    assert b.balance("a") == 100
    assert b.settle(tok) is True

def test_expiry(M):
    a = mk(M, b"k1"); b = mk(M, b"k1")
    tok = a.create_payment("a","b",30, ttl=60)
    assert b.settle(tok, now=time.time()+120) is False
    assert b.balance("a") == 100
    assert b.settle(tok, now=time.time()+10) is True

def test_uniqueness(M):
    l = mk(M)
    assert len({l.create_payment("a","b",1) for _ in range(1000)}) == 1000

def test_len(M):
    l = M.MeshLedger(secret=b"k")
    l.open_account("a", 100); l.open_account("b", 50)
    assert len(l) == 2
    l.open_account("c", 10)
    assert len(l) == 3

def test_verify_token_does_not_mutate(M):
    l = M.MeshLedger(secret=b"k")
    l.open_account("a", 100); l.open_account("b", 50)
    tok = l.create_payment("a", "b", 30)
    assert l.verify_token(tok) is True
    assert l.balance("a") == 100
    assert l.balance("b") == 50
    assert l.settle(tok) is True
    assert l.verify_token(tok) is False

def test_verify_token_rejects_bad(M):
    l = M.MeshLedger(secret=b"k")
    l.open_account("a", 100); l.open_account("b", 50)
    assert l.verify_token(None) is False
    assert l.verify_token(12345) is False
    assert l.verify_token("garbage") is False
    tok = l.create_payment("a", "b", 30)
    bad = tok[:-1] + ("0" if tok[-1] != "0" else "1")
    assert l.verify_token(bad) is False
