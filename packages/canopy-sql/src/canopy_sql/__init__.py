"""SQL built from literal pieces and bound values, and a database's rows read and written as typed records (D125).

`canopy_sql.sql` builds a statement and runs it; `canopy_sql.orm` starts one from a row type, and reads its rows as that
type. It is a library: it opens no connection, knows no table, and imports nothing from canopy.
"""
