"""
ClassPulse Core Domain Classes & Automated Unit Test Suite (Step 9)
Maps 1-to-1 to the UML Class Diagram in docs/06_uml_diagrams.md.
Run with: python3 -m unittest discover -s tests -v
"""

import csv
import io
import re
import unittest
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Core OOD Domain Classes (matching docs/06_uml_diagrams.md)
# ---------------------------------------------------------------------------

@dataclass
class Student:
    student_id: str
    first_name: str
    last_name: str
    email: str
    group: str

    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class RosterParser:
    """Parses course participant CSVs, trims whitespace, and filters out staff."""

    def parse_csv(self, csv_text: str) -> List[Student]:
        reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
        students: List[Student] = []
        for idx, row in enumerate(reader, start=1):
            group = (row.get("קבוצות") or row.get("group") or "").strip()
            if not group:
                continue  # Filter out lecturer/TA staff rows without group number
            first = (row.get("שם פרטי") or row.get("first_name") or "").strip()
            last = (row.get("שם משפחה") or row.get("last_name") or "").strip()
            email = (row.get('דוא"ל') or row.get("email") or "").strip().lower()
            students.append(Student(f"STU-{idx:03d}", first, last, email, group))
        return students


@dataclass
class AttendanceRecord:
    student_id: str
    status: str  # PRESENT | MANUAL | ABSENT
    method: str  # CODE | MANUAL
    timestamp: str


class AttendanceSession:
    """Manages attendance lifecycle, idempotent check-ins, and photo discrepancy checks."""

    def __init__(self, session_id: str, course_id: str, tolerance: int = 2) -> None:
        self.session_id = session_id
        self.course_id = course_id
        self.tolerance = tolerance
        self.room_code: Optional[str] = None
        self.is_open: bool = False
        self.photo_count: Optional[int] = None
        self.markers: List[Tuple[float, float]] = []
        self.records: Dict[str, AttendanceRecord] = {}

    def open(self, code: str) -> None:
        self.room_code = code.strip()
        self.is_open = True

    def close(self) -> None:
        self.is_open = False

    def check_in(self, student_id: str, code: str) -> str:
        if not self.is_open:
            return "SESSION_CLOSED"
        if code.strip() != self.room_code:
            return "INVALID_CODE"
        if student_id in self.records:
            return "ALREADY_PRESENT"
        now = datetime.now(timezone.utc).isoformat()
        self.records[student_id] = AttendanceRecord(student_id, "PRESENT", "CODE", now)
        return "OK"

    def mark_manual(self, student_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.records[student_id] = AttendanceRecord(student_id, "MANUAL", "MANUAL", now)

    def set_photo_count(self, count: int, markers: Optional[List[Tuple[float, float]]] = None) -> None:
        self.photo_count = max(0, count)
        self.markers = list(markers) if markers is not None else []

    def add_marker(self, x: float, y: float) -> int:
        self.markers.append((x, y))
        self.photo_count = (self.photo_count or 0) + 1
        return self.photo_count

    def evaluate_discrepancy(self) -> Dict[str, object]:
        checked_in = len(self.records)
        if self.photo_count is None:
            return {"status": "NO_PHOTO", "checked_in": checked_in, "photo_count": None, "delta": 0}
        delta = checked_in - self.photo_count
        if abs(delta) <= self.tolerance:
            status = "MATCHED"
        elif delta > self.tolerance:
            status = "OVER_REPORTED"
        else:
            status = "UNDER_REPORTED"
        return {"status": status, "checked_in": checked_in, "photo_count": self.photo_count, "delta": delta}


class SpreadsheetExporter:
    """Exports attendance session to Excel-compatible UTF-8 BOM CSV."""

    def to_utf8_bom_csv(self, roster: List[Student], session: AttendanceSession) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        disc = session.evaluate_discrepancy()
        writer.writerow(["Session ID", session.session_id, "Photo Count", disc["photo_count"], "Delta", disc["delta"]])
        writer.writerow(["First Name", "Last Name", "Email", "Status", "Method", "Timestamp"])
        for stu in roster:
            rec = session.records.get(stu.student_id)
            if rec:
                writer.writerow([stu.first_name, stu.last_name, stu.email, rec.status, rec.method, rec.timestamp])
            else:
                writer.writerow([stu.first_name, stu.last_name, stu.email, "ABSENT", "-", "-"])
        return "\ufeff" + buf.getvalue()


@dataclass
class Comment:
    comment_id: str
    author_label: str
    category: str
    text: str
    sync_status: str = "SYNCED"
    resolved: bool = False


class CommentService:
    """Handles live and offline-queued student comments."""

    def __init__(self) -> None:
        self.comments: List[Comment] = []
        self.offline_queue: List[Comment] = []

    def submit_comment(self, author: str, text: str, category: str, anon: bool, is_online: bool = True) -> Comment:
        clean = text.strip()
        if not clean or len(clean) > 280:
            raise ValueError("Comment must be between 1 and 280 characters.")
        label = "Anonymous" if anon else author.strip()
        cid = f"CMT-{len(self.comments) + len(self.offline_queue) + 1:03d}"
        comment = Comment(cid, label, category, clean, "SYNCED" if is_online else "PENDING_SYNC")
        if is_online:
            self.comments.append(comment)
        else:
            self.offline_queue.append(comment)
        return comment

    def sync_offline_queue(self) -> int:
        count = len(self.offline_queue)
        for item in self.offline_queue:
            item.sync_status = "SYNCED"
            self.comments.append(item)
        self.offline_queue.clear()
        return count


class Poll:
    """KISS single-question live poll with single-vote enforcement."""

    def __init__(self, poll_id: str, question: str, options: List[str]) -> None:
        self.poll_id = poll_id
        self.question = question
        self.is_open = True
        self.options: Dict[str, int] = {opt: 0 for opt in options}
        self.voter_choices: Dict[str, str] = {}

    def cast_vote(self, voter_id: str, option: str) -> bool:
        if not self.is_open or option not in self.options:
            return False
        if voter_id in self.voter_choices:
            prev = self.voter_choices[voter_id]
            self.options[prev] -= 1
        self.voter_choices[voter_id] = option
        self.options[option] += 1
        return True

    def close(self) -> None:
        self.is_open = False

    def get_percentages(self) -> Dict[str, float]:
        total = sum(self.options.values())
        if total == 0:
            return {opt: 0.0 for opt in self.options}
        return {opt: round((cnt / total) * 100.0, 1) for opt, cnt in self.options.items()}


class HomeworkReviewService:
    """Normalizes GitHub repo URLs and computes peer comparison percentiles."""

    GITHUB_RE = re.compile(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+)", re.IGNORECASE)

    def normalize_github_url(self, raw_url: str) -> str:
        match = self.GITHUB_RE.match(raw_url.strip())
        if not match:
            raise ValueError("Not a valid GitHub repository URL.")
        owner, repo = match.group(1), match.group(2)
        if repo.endswith(".git"):
            repo = repo[:-4]
        return f"{owner}/{repo}"

    def compute_peer_percentile(self, score: float, cohort_scores: List[float]) -> float:
        if not cohort_scores:
            return 100.0
        below_or_equal = sum(1 for s in cohort_scores if s <= score)
        return round((below_or_equal / len(cohort_scores)) * 100.0, 1)


# ---------------------------------------------------------------------------
# Automated Unit & Edge-Case Test Suite (15 Tests)
# ---------------------------------------------------------------------------

class TestClassPulseCore(unittest.TestCase):
    SAMPLE_CSV = (
        'שם פרטי,שם משפחה,"דוא""ל",קבוצות\n'
        "מיכל ,אפריים,michal@example.com,3\n"
        "דניאל,כהן,daniel@example.com,3\n"
        "בועז,בן משה,benmo@ariel.ac.il,\n"
    )

    # RosterParser tests
    def test_rp01_parse_students_and_filter_staff(self):
        students = RosterParser().parse_csv(self.SAMPLE_CSV)
        self.assertEqual(len(students), 2)
        self.assertEqual(students[0].first_name, "מיכל")  # trailing space trimmed

    # AttendanceSession tests
    def test_as01_happy_check_in(self):
        sess = AttendanceSession("S1", "130158")
        sess.open("4829")
        self.assertEqual(sess.check_in("STU-001", "4829"), "OK")
        self.assertEqual(len(sess.records), 1)

    def test_as02_duplicate_check_in_idempotent(self):
        sess = AttendanceSession("S1", "130158")
        sess.open("4829")
        self.assertEqual(sess.check_in("STU-001", "4829"), "OK")
        self.assertEqual(sess.check_in("STU-001", "4829"), "ALREADY_PRESENT")
        self.assertEqual(len(sess.records), 1)

    def test_as03_invalid_and_closed_session_rejected(self):
        sess = AttendanceSession("S1", "130158")
        sess.open("4829")
        self.assertEqual(sess.check_in("STU-001", "9999"), "INVALID_CODE")
        sess.close()
        self.assertEqual(sess.check_in("STU-001", "4829"), "SESSION_CLOSED")

    def test_as04_discrepancy_matched(self):
        sess = AttendanceSession("S1", "130158", tolerance=2)
        sess.open("4829")
        for i in range(5):
            sess.check_in(f"STU-{i}", "4829")
        sess.set_photo_count(6)
        self.assertEqual(sess.evaluate_discrepancy()["status"], "MATCHED")

    def test_as05_discrepancy_over_reported_proxy_alert(self):
        sess = AttendanceSession("S1", "130158", tolerance=2)
        sess.open("4829")
        for i in range(10):
            sess.check_in(f"STU-{i}", "4829")
        sess.set_photo_count(5)
        res = sess.evaluate_discrepancy()
        self.assertEqual(res["status"], "OVER_REPORTED")
        self.assertEqual(res["delta"], 5)

    def test_as06_discrepancy_under_reported(self):
        sess = AttendanceSession("S1", "130158", tolerance=2)
        sess.open("4829")
        sess.check_in("STU-1", "4829")
        sess.set_photo_count(8)
        res = sess.evaluate_discrepancy()
        self.assertEqual(res["status"], "UNDER_REPORTED")
        self.assertEqual(res["delta"], -7)

    def test_as07_manual_marker_updates_photo_count(self):
        sess = AttendanceSession("S1", "130158", tolerance=1)
        sess.open("4829")
        sess.check_in("STU-1", "4829")
        sess.check_in("STU-2", "4829")
        sess.set_photo_count(1)
        self.assertEqual(sess.add_marker(0.5, 0.5), 2)
        self.assertEqual(sess.evaluate_discrepancy()["status"], "MATCHED")

    # SpreadsheetExporter tests
    def test_se01_utf8_bom_csv_export(self):
        roster = RosterParser().parse_csv(self.SAMPLE_CSV)
        sess = AttendanceSession("S1", "130158")
        sess.open("4829")
        sess.check_in(roster[0].student_id, "4829")
        sess.set_photo_count(1)
        out = SpreadsheetExporter().to_utf8_bom_csv(roster, sess)
        self.assertTrue(out.startswith("\ufeff"))
        self.assertIn("מיכל", out)
        self.assertIn("PRESENT", out)
        self.assertIn("ABSENT", out)

    # CommentService tests
    def test_cs01_anonymous_online_comment(self):
        svc = CommentService()
        c = svc.submit_comment("Dana", "Can you repeat SOLID?", "Question", anon=True, is_online=True)
        self.assertEqual(c.author_label, "Anonymous")
        self.assertEqual(c.sync_status, "SYNCED")

    def test_cs02_offline_queue_and_sync(self):
        svc = CommentService()
        c = svc.submit_comment("Omer", "Great analogy!", "Suggestion", anon=False, is_online=False)
        self.assertEqual(c.sync_status, "PENDING_SYNC")
        self.assertEqual(len(svc.comments), 0)
        synced = svc.sync_offline_queue()
        self.assertEqual(synced, 1)
        self.assertEqual(len(svc.comments), 1)
        self.assertEqual(svc.comments[0].sync_status, "SYNCED")

    def test_cs03_invalid_comment_blocked(self):
        svc = CommentService()
        with self.assertRaises(ValueError):
            svc.submit_comment("Dana", "   ", "Question", anon=False)
        with self.assertRaises(ValueError):
            svc.submit_comment("Dana", "x" * 281, "Question", anon=False)

    # Poll tests
    def test_pl01_vote_change_and_percentages(self):
        poll = Poll("P1", "Clear so far?", ["Yes", "Somewhat", "No"])
        self.assertTrue(poll.cast_vote("U1", "Yes"))
        self.assertTrue(poll.cast_vote("U2", "Yes"))
        self.assertTrue(poll.cast_vote("U3", "No"))
        # U2 changes vote from Yes -> Somewhat (should not double-count)
        self.assertTrue(poll.cast_vote("U2", "Somewhat"))
        self.assertEqual(sum(poll.options.values()), 3)
        pct = poll.get_percentages()
        self.assertEqual(pct["Yes"], 33.3)
        self.assertEqual(pct["Somewhat"], 33.3)

    def test_pl02_closed_poll_blocks_votes(self):
        poll = Poll("P1", "Clear?", ["Yes", "No"])
        poll.close()
        self.assertFalse(poll.cast_vote("U1", "Yes"))

    # HomeworkReviewService tests
    def test_hr01_github_url_normalization_and_percentile(self):
        svc = HomeworkReviewService()
        self.assertEqual(
            svc.normalize_github_url("https://github.com/nilco142199-wq/I2SEex1.git"),
            "nilco142199-wq/I2SEex1",
        )
        self.assertEqual(
            svc.normalize_github_url("https://github.com/guy1234599/Software-Engineering-Ex1-3D-Projection/blob/main/START_HERE.md"),
            "guy1234599/Software-Engineering-Ex1-3D-Projection",
        )
        with self.assertRaises(ValueError):
            svc.normalize_github_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(svc.compute_peer_percentile(88, [70, 75, 80, 85, 92]), 80.0)


if __name__ == "__main__":
    unittest.main()
