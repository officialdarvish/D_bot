"""One additive migration, run under the existing startup lock in both processes."""
from sqlalchemy import inspect


async def ensure_order_columns(conn):
    columns = await conn.run_sync(lambda c: {x['name'] for x in inspect(c).get_columns('orders')})
    for name, kind in (('paid_at', 'TIMESTAMP'), ('payment_intent', 'VARCHAR(64)')):
        if name not in columns:
            await conn.exec_driver_sql(f'ALTER TABLE orders ADD COLUMN {name} {kind}')
    await conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_orders_payment_intent ON orders(payment_intent)')
    await conn.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_orders_paid_at ON orders(paid_at)')
    wallet = await conn.run_sync(lambda c: {x['name'] for x in inspect(c).get_columns('wallet_transactions')})
    if 'operation_id' not in wallet:
        await conn.exec_driver_sql('ALTER TABLE wallet_transactions ADD COLUMN operation_id VARCHAR(96)')
    await conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_wallet_transactions_operation_id '
                               'ON wallet_transactions(operation_id)')
    if 'commission_order_id' not in wallet:
        await conn.exec_driver_sql('ALTER TABLE wallet_transactions ADD COLUMN commission_order_id INTEGER')
    await conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_wallet_transactions_commission_order_id '
                               'ON wallet_transactions(commission_order_id)')

    panel = 'pasarguard_panel_orders'
    if await conn.run_sync(lambda c: inspect(c).has_table(panel)):
        names = await conn.run_sync(lambda c: {x['name'] for x in inspect(c).get_columns(panel)})
        if 'delivery_started' not in names:
            await conn.exec_driver_sql('ALTER TABLE pasarguard_panel_orders ADD COLUMN delivery_started TIMESTAMP')
