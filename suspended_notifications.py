"""List the currently suspended notifications in one assigned case."""
import argparse
import base64
import json

import psycopg

from evidence import Store
from handoff import configured
from notification_worker import MAX_FAILURES


def read_cursor(cursor, tenant_id, case_id):
    if cursor is None:
        return ''
    try:
        payload = base64.b64decode(cursor, altchars=b'-_', validate=True)
        fields = json.loads(payload)
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError("Invalid suspension cursor.") from error
    if (not isinstance(fields, list) or len(fields) != 4
            or fields[0] != 'suspensions-v1' or not isinstance(fields[3], str)
            or not fields[3] or '\x00' in fields[3]):
        raise ValueError("Invalid suspension cursor.")
    if fields[1:3] != [tenant_id, case_id]:
        raise ValueError("Cursor belongs to a different assignment.")
    return fields[3]


def read_children(conn, tenant_id, case_id, after, limit):
    rows = conn.execute("""
        SELECT child_id FROM analyst_correction_inbox
        WHERE tenant_id=%s AND case_id=%s AND escalated_at IS NOT NULL
          AND notification_acked_at IS NULL AND notification_failures >= %s
          AND child_id COLLATE "C" > %s
        ORDER BY child_id COLLATE "C" LIMIT %s
    """, (tenant_id, case_id, MAX_FAILURES, after, limit)).fetchall()
    return [row[0] for row in rows]


def list_suspended(desk, case_id, limit=25, cursor=None):
    desk.authorize(case_id)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Page size must be between 1 and 100.")
    after = read_cursor(cursor, desk.tenant_id, case_id)
    with psycopg.connect(desk.dsn) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        ids = read_children(conn, desk.tenant_id, case_id, after, limit + 1)
    children = ids[:limit]
    next_cursor = None
    if len(ids) > limit:
        fields = ['suspensions-v1', desk.tenant_id, case_id, children[-1]]
        next_cursor = base64.urlsafe_b64encode(json.dumps(fields).encode()).decode('ascii')
    return {'children': children, 'next_cursor': next_cursor}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', required=True)
    parser.add_argument('--limit', type=int, default=25)
    parser.add_argument('--cursor')
    args = parser.parse_args()
    desk = configured(Store())
    if desk is None:
        parser.error("Configure the local review database and desk assignment.")
    try:
        page = list_suspended(desk, args.case, args.limit, args.cursor)
    except (PermissionError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(page))
