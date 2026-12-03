"""Read a user's own challenge history and derive profile statistics."""

from datetime import date, datetime, timedelta, timezone

from .database.connection import connect


def summarize(attempts, submissions, today=None):
    today = today or datetime.now(timezone.utc).date()
    attempted = {row['challenge_id'] for row in attempts}
    solved = set()
    activity = {}
    scores = {}
    for row in sorted(submissions, key=lambda item: (item['created_at'], str(item.get('id', '')))):
        day = row['created_at'].astimezone(timezone.utc).date().isoformat()
        activity[day] = activity.get(day, 0) + 1
        report = row.get('report') or {}
        if row['status'] != 'completed' or not isinstance(report, dict):
            continue
        checks = report.get('correctness') or {}
        if not isinstance(checks, dict):
            continue
        passed, total = checks.get('passed'), checks.get('total')
        visible = checks.get('visible_tests')
        if (report.get('result') == 'passed' and checks.get('status') == 'completed'
                and type(passed) is int and type(total) is int and total > 0 and passed == total
                and isinstance(visible, dict) and visible.get('status') == 'passed'):
            solved.add(row['challenge_id'])
        if (checks.get('status') == 'completed' and type(passed) is int and type(total) is int
                and total > 0 and 0 <= passed <= total and report.get('result') in ('passed', 'partially_passed', 'not_passed')):
            scores[row['challenge_id']] = 100 * passed / total

    days = sorted(date.fromisoformat(day) for day in activity)
    longest = streak = 0
    previous = None
    for day in days:
        streak = streak + 1 if previous and day == previous + timedelta(days=1) else 1
        longest = max(longest, streak)
        previous = day
    current = streak if days and days[-1] in (today, today - timedelta(days=1)) else 0
    return {'attempted': len(attempted), 'solved': len(solved), 'submissions': len(submissions),
            'checks_passed_percent': round(sum(scores.values()) / len(scores), 1) if scores else None,
            'accuracy_challenges': len(scores), 'activity': activity,
            'current_streak': current, 'longest_streak': longest, 'active_days': len(days),
            'challenge_status': {item: ('solved' if item in solved else 'attempted') for item in attempted}}


def get_profile(database_url, user):
    with connect(database_url) as db:
        attempts = db.execute('''SELECT a.thread_id AS id, a.challenge_id, c.title, a.created_at
            FROM agent_workspaces a JOIN challenges c ON c.id = a.challenge_id
            WHERE a.user_id = %s ORDER BY a.created_at DESC, a.thread_id DESC''', (user['id'],)).fetchall()
        submissions = db.execute('''SELECT s.id, s.attempt_id, a.challenge_id, c.title,
            s.status, s.report, s.created_at FROM submissions s
            JOIN agent_workspaces a ON a.thread_id = s.attempt_id
            JOIN challenges c ON c.id = a.challenge_id
            WHERE a.user_id = %s ORDER BY s.created_at DESC, s.id DESC''', (user['id'],)).fetchall()
    data = summarize(attempts, submissions)
    recent = [{'id': row['id'], 'attempt_id': row['attempt_id'], 'challenge_id': row['challenge_id'],
               'title': row['title'], 'status': row['status'], 'result': row['report'].get('result') if isinstance(row['report'], dict) else None,
               'created_at': row['created_at']} for row in submissions[:50]]
    return {'user': {key: user.get(key) for key in ('id', 'email', 'display_name', 'picture_url')},
            'summary': data, 'attempts': attempts, 'recent_submissions': recent}


def get_submissions(database_url, user_id, limit=20, offset=0):
    with connect(database_url) as db:
        return db.execute('''SELECT s.id, s.attempt_id, a.challenge_id, c.title, s.status,
            s.report ->> 'result' AS result, s.created_at FROM submissions s
            JOIN agent_workspaces a ON a.thread_id = s.attempt_id
            JOIN challenges c ON c.id = a.challenge_id
            WHERE a.user_id = %s ORDER BY s.created_at DESC, s.id DESC LIMIT %s OFFSET %s''',
            (user_id, limit, offset)).fetchall()


def get_report(database_url, user_id, submission_id):
    with connect(database_url) as db:
        return db.execute('''SELECT s.id, s.attempt_id, s.status, s.report, s.created_at, c.title
            FROM submissions s JOIN agent_workspaces a ON a.thread_id = s.attempt_id
            JOIN challenges c ON c.id = a.challenge_id
            WHERE s.id = %s AND a.user_id = %s''', (submission_id, user_id)).fetchone()
