Fixed `DatabaseManager.head()` and `DatabaseManager.tail()` leaking a database session on every call. Both built their query from a bare `sessionmaker()` call that was never entered as a context manager, so the `SELECT` ran in a transaction that was never committed or closed. The connection stayed `idle in transaction` on the server, holding a lock on the `measurements` table until the Python process ended, which could block schema changes and queue every query behind them. Both now run inside `with self.session()`.

`get_engine()` also sets `pool_pre_ping`, `pool_recycle` and a connection timeout, so a connection dropped by the network is replaced instead of raising on the next query, and identifies itself to PostgreSQL as `qililab` in `pg_stat_activity.application_name`. Extra `create_engine` arguments can be passed through to override these defaults.

`DatabaseManager` gained a `close()` method and context manager support, which dispose of the engine and close its pooled connections:

```python
with ql.get_db_manager() as db:
    measurements = db.tail(order_limit=10)
```
