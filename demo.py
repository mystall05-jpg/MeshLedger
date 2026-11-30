from meshledger import MeshLedger

print('=== Sangre Grande Market - Offline Demo ===')
print('User has $10. Two vendors offline. User tries to pay $10 twice.')

a = MeshLedger(secret=b'0'*32)
b = MeshLedger(secret=b'0'*32)
for ledger in [a, b]:
    ledger.open_account('user', 10)
    ledger.open_account('vendor', 0)

t1 = a.create_payment('user', 'vendor', 10)
t2 = b.create_payment('user', 'vendor', 10)
a.settle(t1)
b.settle(t2)
print(f'Phone A: vendor balance = {a.balance("vendor")}')
print(f'Phone B: vendor balance = {b.balance("vendor")}')

conflicts = a.merge(b)
print(f'\nPhones sync at market...')
if conflicts:
    print(f'DOUBLE-SPEND CAUGHT: {len(conflicts)} conflicting payments')
    print('Vendor: do NOT release goods, payment rejected')
else:
    print('OK: No conflict')

print('\n--- Honest case ---')
c = MeshLedger(secret=b'0'*32); d = MeshLedger(secret=b'0'*32)
for ledger in [c, d]:
    ledger.open_account('user', 10); ledger.open_account('vendor', 0)
c.settle(c.create_payment('user', 'vendor', 6))
d.settle(d.create_payment('user', 'vendor', 4))
print(f'Merge honest 6+4: {c.merge(d)} -> OK, release goods')
