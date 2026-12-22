"""The card for issue #341 (work/341/card.md), as tests. Each marked test fails today for the
reason its card line gives; the marks come off in the pull request that builds it. An unmarked
test passes today and must still pass then.

Everything runs through `guard.run`, against a stand-in that holds a small history of commits and
works out every answer from it, so a build may ask about main in any way it likes."""

import json
import re
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from tools.loop_guard import guard

from tests.test_loop_guard_github import BOT, REQUIRED, comment, http_error
from tests.test_loop_guard_rules import AGENT, CONFIG, REPO, ROOT, report_body, review_body

READY = CONFIG.labels["ready"]
STUCK = CONFIG.labels["not_converging"]
ESCALATED = CONFIG.labels["escalated"]
# The card's fixed words. The field is `main-reviewed`, which `review` below writes.
MOVED = "main has moved"
CLASHES, NO_CLASH, UNKNOWN = "clashes: yes", "clashes: no", "clashes: unknown"

# After any date before which the guard, or its build, exempts a pull request.
OPENED = "2027-06-01T08:00:00Z"
MODELS = ("claude-opus-5-6", "claude-fable-5-2")

# main, oldest first, and a commit that main could be replaced with.
MAIN_0, MAIN_1, MAIN_2, MAIN_3, MAIN_4, MAIN_5 = (digit * 40 for digit in "012345")
REPLACED = "6" * 40
WORK = "a" * 40  # the pull request's first commit, made on MAIN_1
PUSHED = "b" * 40  # WORK and a further change, with nothing new from main
WITH_2 = "c" * 40  # WORK with MAIN_2 brought in
FIXED = "d" * 40  # WITH_2 and a fix
WITH_3 = "e" * 40  # FIXED with MAIN_3 brought in
WITH_4 = "7" * 40  # and so on
WITH_5 = "8" * 40
PUSHED_WITH_2 = "9" * 40  # PUSHED with MAIN_2 brought in, after the review of PUSHED
HISTORY = {
    MAIN_0: [],
    MAIN_1: [MAIN_0],
    MAIN_2: [MAIN_1],
    MAIN_3: [MAIN_2],
    MAIN_4: [MAIN_3],
    MAIN_5: [MAIN_4],
    REPLACED: [MAIN_0],
    WORK: [MAIN_1],
    PUSHED: [WORK],
    WITH_2: [WORK, MAIN_2],
    FIXED: [WITH_2],
    WITH_3: [FIXED, MAIN_3],
    WITH_4: [WITH_3, MAIN_4],
    WITH_5: [WITH_4, MAIN_5],
    PUSHED_WITH_2: [PUSHED, MAIN_2],
}


def review(commit, main, verdict="ready", blocking="0", hour=10):
    """A loop review of `commit` whose block names `main`, or names none."""
    named = {"model_start": MODELS[1], "model": MODELS[1]}
    if main is not None:
        named["main_reviewed"] = main
    return {
        "id": hour,
        "user": {"login": AGENT},
        "state": "COMMENTED",
        "submitted_at": f"2027-06-01T{hour}:00:00Z",
        "commit_id": commit,
        "body": review_body(verdict, blocking, head_reviewed=commit, **named),
    }


def changes(commit, main, blocking, hour):
    return review(commit, main, "changes", blocking, hour)


class Platform(guard.GitHub):
    """Stands in for GitHub: answers any reasonable question from one history, and keeps what the
    guard writes. A read or write it does not know fails the test by name."""

    def __init__(self, head, main, reviews, labels=(), history=None, number=500):
        super().__init__(REPO, "")
        self.head, self.main, self.reviews = head, main, list(reviews)
        self.labels, self.history, self.number = set(labels), history or HISTORY, number
        self.comments, self.writes = [], []
        self.briefs = [comment(900, "**Brief `brief-264-engineer-r0`** do it", issue=264)]
        self.checks = list(REQUIRED)
        self.author = AGENT
        self.body = report_body(model_start=MODELS[0], model=MODELS[0])
        self.base_sha = MAIN_1  # GitHub leaves it old when main moves
        self.clash = False
        self.up_to_date_required = True  # the platform's own setting; without it, no "behind"
        self.reads_until_worked_out = 0  # GitHub says "unknown" while it works a merge out
        self.failure = None  # makes the error that every question about main then gets

    def call(self, method, path, payload=None):
        path, _, query = path.partition("?")
        path = urllib.parse.unquote(path)
        if method != "GET":
            self.writes.append((method, path, payload))
            return self._write(method, path, payload)
        asked = {key: values[0] for key, values in urllib.parse.parse_qs(query).items()}
        answer = self._read(path, asked)
        key = "check_runs" if path.endswith("/check-runs") else ""
        items = answer[key] if key else answer
        if isinstance(items, list):
            size, page = int(asked.get("per_page", 30)), int(asked.get("page", 1))
            items = items[(page - 1) * size : page * size]
        return {key: items} if key else items

    # --- what the guard may write ---

    def _write(self, method, path, payload):
        labels, one_label = f"issues/{self.number}/labels", f"issues/{self.number}/labels/"
        if (method, path) == ("POST", labels):
            self.labels |= set(payload["labels"])
        elif (method, path) == ("PUT", labels):
            self.labels = set(payload["labels"])
        elif method == "DELETE" and path.startswith(one_label):
            self.labels.remove(path.removeprefix(one_label))
        elif (method, path) == ("POST", f"issues/{self.number}/comments"):
            number = 1000 + len(self.comments)
            self.comments.append(comment(number, payload["body"], BOT, self.number))
        elif method == "PATCH" and path.startswith("issues/comments/"):
            found = [one for one in self.comments if path.endswith(f"/{one['id']}")]
            found[0]["body"] = payload["body"]
        else:
            raise AssertionError(f"S1: the guard may not write {method} {path}")

    # --- what it may read ---

    def _read(self, path, asked):
        here = f"pulls/{self.number}"
        known = {
            "": lambda: {"default_branch": "main"},
            here: self._pull,
            f"{here}/reviews": lambda: self.reviews,
            f"{here}/commits": lambda: self._commits(self._holds(self.head) - self._holds("main")),
            f"issues/{self.number}": self._pull,
            f"issues/{self.number}/comments": lambda: self.comments,
            f"issues/{self.number}/labels": self._label_list,
        }
        if path in known:
            return known[path]()
        if path.startswith("issues/comments/"):
            for one in (*self.comments, *self.briefs):
                if path.endswith(f"/{one['id']}"):
                    return one
            raise http_error(404)
        if match := re.fullmatch(r"commits/(.+)/check-runs", path):
            self._commit(match[1])
            return {"check_runs": self.checks}
        return self._read_about_main(path, asked)

    def _read_about_main(self, path, asked):
        if self.failure:
            raise self.failure()
        if match := re.fullmatch(r"compare/(.+?)\.\.\.(.+)", path):
            return self._compare(match[1], match[2])
        if match := re.fullmatch(r"(?:git/)?commits/(.+)", path):
            return self._one(self._commit(match[1]))
        if path == "commits":
            return self._commits(self._holds(asked.get("sha", "main")))
        if path == "branches/main":
            return {"name": "main", "commit": self._one(self.main)}
        reference = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.main}}
        if path in ("git/ref/heads/main", "git/refs/heads/main"):
            return reference
        if path == "git/matching-refs/heads/main":
            return [reference]
        raise AssertionError(f"the stand-in does not know how to answer: GET {path}")

    def _pull(self):
        unknown = self.reads_until_worked_out > 0 or self.failure is not None
        self.reads_until_worked_out = max(0, self.reads_until_worked_out - 1)
        behind = not self._holds("main") <= self._holds(self.head)
        clash = behind and self.clash
        if unknown:
            state = "unknown"
        elif clash:
            state = "dirty"
        else:  # nobody has approved, so it is "blocked" and never "clean"
            state = "behind" if behind and self.up_to_date_required else "blocked"
        return {
            "number": self.number,
            "state": "open",
            "user": {"login": self.author},
            "created_at": OPENED,
            "body": self.body,
            "labels": self._label_list(),
            "head": {"sha": self.head, "ref": "work"},
            "base": {"sha": self.base_sha, "ref": "main", "repo": {"default_branch": "main"}},
            "mergeable": None if unknown else not clash,
            "mergeable_state": state,
        }

    def _label_list(self):
        return [{"name": name} for name in sorted(self.labels)]

    def _commit(self, name):
        """The commit a name stands for: a branch, with or without its owner, or an id."""
        name = name.rpartition(":")[2].removeprefix("refs/").removeprefix("heads/")
        names = {"main": self.main, "HEAD": self.main, "work": self.head}
        name = names.get(name, name)
        found = [commit for commit in self.history if len(name) >= 7 and commit.startswith(name)]
        if len(found) != 1:
            raise http_error(404)
        return found[0]

    def _holds(self, name):
        """Every commit that the one named contains, itself included."""
        found, left = set(), [self._commit(name)]
        while left:
            commit = left.pop()
            if commit not in found:
                found.add(commit)
                left += [parent for parent in self.history[commit] if parent in self.history]
        return found

    def _one(self, commit):
        return {"sha": commit, "parents": [{"sha": parent} for parent in self.history[commit]]}

    def _commits(self, commits):
        """Newest first: a commit always holds more than any commit it contains."""
        order = sorted(commits, key=lambda commit: len(self._holds(commit)), reverse=True)
        return [self._one(commit) for commit in order]

    def _compare(self, base, head):
        old, new = self._holds(base), self._holds(head)
        ahead, behind = len(new - old), len(old - new)
        status = {(False, False): "identical", (True, False): "ahead", (False, True): "behind"}
        return {
            "status": status.get((ahead > 0, behind > 0), "diverged"),
            "ahead_by": ahead,
            "behind_by": behind,
            "total_commits": ahead,
            "base_commit": self._one(self._commit(base)),
            "merge_base_commit": self._commits(old & new)[0],
            "commits": self._commits(new - old)[::-1],
        }


class PartlyUnreadable(Platform):
    """Main's newest commit can be read, but every comparison of two commits fails. From the
    review."""

    partly = None  # makes the error

    def _read_about_main(self, path, asked):
        if path.startswith("compare/") or path == "commits" or path.endswith("/commits"):
            raise self.partly()
        return super()._read_about_main(path, asked)

    def _read(self, path, asked):
        if path == f"pulls/{self.number}/commits":
            raise self.partly()
        return super()._read(path, asked)


FAILURES = (
    lambda: http_error(500),
    lambda: http_error(404),
    lambda: urllib.error.URLError("no answer"),
    TimeoutError,
)


def recorded():
    """Pull request 343 as GitHub returned it on 22 December at 21:20, six minutes after its
    review, with the commits of its branch and of main."""
    path = ROOT / "tests/fixtures/loop_guard/main-moved-343.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    pull = data["pull"]
    labels = [label["name"] for label in pull["labels"]]
    platform = Platform(
        pull["head"]["sha"], data["main"], data["reviews"], labels, data["commits"], pull["number"]
    )
    platform.briefs, platform.checks = data["briefs"], data["checks"]
    platform.body, platform.base_sha = pull["body"], pull["base"]["sha"]
    return platform, data


class CardCase(unittest.TestCase):
    def setUp(self):
        # A build may wait before it asks again. The tests do not.
        self.enterContext(mock.patch("time.sleep"))

    def run_guard(self, platform):
        """One run. A read that failed may end it: what then counts is what it left behind."""
        try:
            guard.run(platform, platform.number, CONFIG, dry_run=False)
        except urllib.error.HTTPError as error:
            error.close()
        except (urllib.error.URLError, TimeoutError):
            pass

    def after_a_run(self, *arguments, **settings):
        platform = Platform(*arguments)
        for name, value in settings.items():
            self.assertTrue(hasattr(platform, name), name)
            setattr(platform, name, value)
        self.run_guard(platform)
        return platform

    def assert_not_ready(self, line, platform):
        self.assertNotIn(READY, platform.labels, f"{line}: `{READY}` speaks for unreviewed code")

    def assert_withheld(self, line, head, main, held, **settings):
        """No `loop:ready` after a review of `head`, which holds the main `held`, now that main is
        at `main`: given or kept, and whichever of the two the review names."""
        for labels in ((), (READY,)):
            for named in (held, main):
                reviews = [review(head, named)]
                platform = self.after_a_run(head, main, reviews, labels, **settings)
                self.assert_not_ready(line, platform)

    def assert_ready(self, line, platform):
        self.assertIn(READY, platform.labels, f"{line}: `{READY}` is missing")

    def assert_says_why(self, line, platform, *clash):
        """Exactly one comment, which says that main has moved and one of `clash`."""
        said = [one["body"].lower() for one in platform.comments]
        self.assertEqual(len(said), 1, f"{line}: one comment says why")
        self.assertIn(MOVED, said[0], f"{line}: the comment says why")
        found = [words for words in (CLASHES, NO_CLASH, UNKNOWN) if words in said[0]]
        self.assertEqual(len(found), 1, f"{line}: the comment says one thing about a clash")
        self.assertIn(found[0], clash, f"{line}: the comment says whether it clashes")

    def assert_does_not_say_moved(self, line, platform):
        for one in platform.comments:
            self.assertNotIn(MOVED, one["body"].lower(), f"{line}: main has not moved")

    def assert_stuck(self, line, platform):
        self.assertIn(STUCK, platform.labels, f"{line}: `{STUCK}` is missing")

    def assert_not_stuck(self, line, platform):
        self.assertNotIn(STUCK, platform.labels, f"{line}: a moved main is not a stuck loop")
        self.assertNotIn(ESCALATED, platform.labels, f"{line}: a moved main is not an escalation")


class StandInTests(CardCase):
    def test_it_answers_as_github_did(self):
        platform, data = recorded()
        head = platform.head
        for asked, one, other in (("main...head", "main", head), ("head...main", head, "main")):
            answer = platform.call("GET", f"compare/{one}...{other}")
            answer["merge_base_commit"].pop("parents")
            real = data["compare"][asked]
            self.assertEqual({key: answer[key] for key in real}, real, asked)
        answer = platform.call("GET", "pulls/343")
        for key in ("mergeable", "mergeable_state", "state", "labels"):
            self.assertEqual(answer[key], data["pull"][key], key)

    def test_every_way_to_ask_for_main_agrees(self):
        platform = Platform(WORK, MAIN_2, [])
        self.assertEqual(platform.call("GET", "branches/main")["commit"]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "git/ref/heads/main")["object"]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "commits/main")["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "commits?sha=main&per_page=1")[0]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "pulls/500")["mergeable_state"], "behind")

    def test_a_read_it_does_not_know_fails_by_name(self):
        with self.assertRaisesRegex(AssertionError, "does not know .* pulls/500/unheard-of"):
            Platform(WORK, MAIN_1, []).call("GET", "pulls/500/unheard-of")


class NeverReadyTests(CardCase):
    """N1 to N4: `loop:ready` on code that nobody reviewed."""

    @unittest.expectedFailure
    def test_n1_main_moved_while_the_review_was_under_way(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)])
        self.assert_not_ready("N1", platform)

    @unittest.expectedFailure
    def test_n1_main_moved_after_the_review(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("N1", platform)

    @unittest.expectedFailure
    def test_n1_main_moved_and_it_clashes(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, clash=True)

    @unittest.expectedFailure
    def test_n1_main_moved_twice_and_was_brought_in_once(self):
        self.assert_withheld("N1", WITH_2, MAIN_3, MAIN_2, base_sha=MAIN_2)

    @unittest.expectedFailure
    def test_n1_main_was_replaced_by_another_commit(self):
        self.assert_withheld("N1", WORK, REPLACED, MAIN_1)

    @unittest.expectedFailure
    def test_n1_the_platforms_own_check_is_off(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, up_to_date_required=False)

    @unittest.expectedFailure
    def test_n1_the_pull_request_shows_a_newer_base_than_its_commit_holds(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, base_sha=MAIN_2)

    @unittest.expectedFailure
    def test_n2_main_could_not_be_read(self):
        for failure in FAILURES:
            self.assert_withheld("N2", WORK, MAIN_2, MAIN_1, failure=failure)
            platform = self.after_a_run(
                WORK, MAIN_2, [review(WORK, MAIN_1)], [READY], failure=failure
            )
            for one in platform.comments:
                self.assertNotIn(NO_CLASH, one["body"].lower(), "N2: nothing shows that")
            self.assert_does_not_say_moved("N5", platform)

    # from the review
    @unittest.expectedFailure
    def test_n2_main_was_read_but_the_comparison_could_not_be(self):
        for failure in FAILURES:
            for labels in ((), (READY,)):
                for named in (MAIN_1, MAIN_2):
                    platform = PartlyUnreadable(WORK, MAIN_2, [review(WORK, named)], labels)
                    platform.partly = failure
                    platform.up_to_date_required = False  # so `mergeable_state` says nothing
                    self.run_guard(platform)
                    self.assert_not_ready("N2", platform)

    @unittest.expectedFailure
    def test_n2_the_merge_is_not_worked_out_yet(self):
        reviews = [review(WORK, MAIN_1)]
        platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], reads_until_worked_out=99)
        self.assert_not_ready("N2", platform)
        self.assert_says_why("N2", platform, UNKNOWN)

    @unittest.expectedFailure
    def test_n2_a_merge_not_worked_out_is_asked_again(self):
        reviews = [review(WORK, MAIN_1)]
        settings = {"clash": True, "reads_until_worked_out": 1}
        platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], **settings)
        self.assert_says_why("N2", platform, UNKNOWN, CLASHES)
        self.run_guard(platform)
        self.assert_says_why("N2", platform, CLASHES)

    @unittest.expectedFailure
    def test_n3_the_review_names_a_newer_main_than_its_commit_holds(self):
        for labels in ((), (READY,)):
            platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_2)], labels)
            self.assert_not_ready("N3", platform)


class NamedMainTests(CardCase):
    """N4, by decision 1: the review names its main."""

    @unittest.expectedFailure
    def test_n4_the_review_names_an_older_main(self):
        platform = self.after_a_run(WITH_2, MAIN_2, [review(WITH_2, MAIN_1)], base_sha=MAIN_2)
        self.assert_not_ready("N4", platform)

    @unittest.expectedFailure
    def test_n4_main_was_moved_back(self):
        reviews = [review(WITH_2, MAIN_2)]
        platform = self.after_a_run(WITH_2, MAIN_1, reviews, [READY], base_sha=MAIN_2)
        self.assert_not_ready("N4", platform)

    @unittest.expectedFailure
    def test_n4_the_review_names_no_main_that_can_be_read(self):
        for named in (None, "", "main", "f" * 40):
            for labels in ((), (READY,)):
                reviews = [review(WORK, named)]
                platform = self.after_a_run(WORK, MAIN_1, reviews, labels)
                self.assert_not_ready("N4", platform)
                self.assert_does_not_say_moved("N5", platform)


class CountingTests(CardCase):
    """N5, N6 and E4: a moved main is not a stuck loop, and hides none."""

    @unittest.expectedFailure
    def test_n5_a_moved_main_is_said_once_and_is_not_a_stuck_loop(self):
        for clash, words in ((False, NO_CLASH), (True, CLASHES)):
            reviews = [review(WORK, MAIN_1)]
            platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], clash=clash)
            self.assert_says_why("N5", platform, words)
            self.assert_not_stuck("N5", platform)
            before = len(platform.writes)
            self.run_guard(platform)
            self.assertEqual(platform.writes[before:], [], "N5: a second run repeats nothing")

    @unittest.expectedFailure
    def test_n5_main_moves_again_and_there_is_still_one_comment(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        platform.main = MAIN_3
        self.run_guard(platform)
        self.assert_says_why("N5", platform, NO_CLASH)
        self.assert_not_stuck("N5", platform)

    def test_n6_a_third_review_that_asks_for_changes_still_stops_the_loop(self):
        reviews = [
            changes(WORK, MAIN_1, "2", 10),
            changes(PUSHED, MAIN_1, "1", 11),
            review(WITH_2, MAIN_2, hour=12),
            changes(WITH_3, MAIN_3, "1", 13),
        ]
        self.assert_stuck("N6", self.after_a_run(WITH_3, MAIN_3, reviews))

    def test_n6_between_two_reviews_that_ask_for_changes_the_count_must_still_fall(self):
        reviews = [changes(WORK, MAIN_1, "1", 10), changes(WITH_2, MAIN_2, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(WITH_2, MAIN_2, reviews))

    def test_n6_a_fault_after_ready_with_no_new_main_is_as_today(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(PUSHED, MAIN_1, reviews))

    def test_n6_naming_a_new_main_does_not_bring_it_in(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_2, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(PUSHED, MAIN_2, reviews))

    # from the review
    def test_n6_bringing_main_in_later_does_not_excuse_an_earlier_fault(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
        platform = self.after_a_run(PUSHED, MAIN_2, reviews)
        self.assert_stuck("N6", platform)
        platform.head = PUSHED_WITH_2
        self.run_guard(platform)
        self.assert_stuck("N6", platform)
        platform.reviews.append(review(PUSHED_WITH_2, MAIN_2, hour=12))
        self.run_guard(platform)
        self.assert_stuck("N6", platform)
        self.assert_not_ready("N6", platform)

    def test_n6_a_history_that_could_not_be_read_excuses_nothing(self):
        for failure in FAILURES:
            reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
            platform = PartlyUnreadable(PUSHED, MAIN_2, reviews, [STUCK, "loop:round-1"])
            platform.partly = failure
            self.run_guard(platform)
            self.assert_stuck("N6", platform)

    @unittest.expectedFailure
    def test_e4_a_fault_found_after_main_was_brought_in_is_an_ordinary_fix_round(self):
        reviews = [review(WORK, MAIN_1), changes(WITH_2, MAIN_2, "1", 11)]
        platform = self.after_a_run(WITH_2, MAIN_2, reviews, base_sha=MAIN_2)
        self.assert_not_stuck("E4", platform)
        self.assertIn("loop:round-1", platform.labels, "E4: it counts as a fix round")
        platform.head = FIXED
        platform.reviews.append(review(FIXED, MAIN_2, hour=12))
        self.run_guard(platform)
        self.assert_ready("E4", platform)


class NowAndAfterTests(CardCase):
    @unittest.expectedFailure
    def test_n7_the_comment_names_no_product(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_says_why("N7", platform, NO_CLASH)
        for product in ("github", "gitlab", "claude", "copilot", "kiro"):
            self.assertNotIn(product, platform.comments[0]["body"].lower(), "N7: a product")

    @unittest.expectedFailure
    def test_e1_pull_request_343(self):
        for labelled in (False, True):
            platform, _ = recorded()
            if not labelled:  # as at 21:14, when the review arrived
                platform.labels.clear()
            self.run_guard(platform)
            self.assert_not_ready("E1", platform)
            self.assert_says_why("E1", platform, NO_CLASH)

    @unittest.expectedFailure
    def test_e2_main_moves_and_nobody_pushes(self):
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)])
        self.assert_ready("E2", platform)
        self.assert_does_not_say_moved("E2", platform)
        platform.main = MAIN_2
        self.run_guard(platform)
        self.assert_not_ready("E2", platform)
        self.assert_says_why("E2", platform, NO_CLASH)

    def test_e3_a_new_review_of_the_new_commit_gives_it_back(self):
        """Passes today, and shows that the rule can still say yes."""
        reviews = [review(WORK, MAIN_1), review(WITH_2, MAIN_2, hour=11)]
        for base in (MAIN_1, MAIN_2):  # whichever the pull request shows
            platform = self.after_a_run(WITH_2, MAIN_2, reviews, base_sha=base)
            self.assert_ready("E3", platform)
            self.assert_does_not_say_moved("E3", platform)

    @unittest.expectedFailure
    def test_e3_the_whole_way_round(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_says_why("E3", platform, NO_CLASH)
        platform.head = WITH_2
        self.run_guard(platform)
        self.assert_not_ready("E3", platform)
        platform.reviews.append(review(WITH_2, MAIN_2, hour=11))
        self.run_guard(platform)
        self.assert_ready("E3", platform)
        self.assert_does_not_say_moved("E3", platform)
        self.assertEqual(len(platform.comments), 1, "E3: still one comment")

    @unittest.expectedFailure
    def test_e3_catching_up_again_and_again_uses_no_fix_round(self):
        """By decision 3 every loop does this at each merge, so it is the ordinary way."""
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)])
        steps = ((WITH_2, MAIN_2), (WITH_3, MAIN_3), (WITH_4, MAIN_4), (WITH_5, MAIN_5))
        for hour, (head, main) in enumerate(steps, start=11):
            platform.main = main
            self.run_guard(platform)
            self.assert_not_ready("E3", platform)
            platform.head = head
            platform.reviews.append(review(head, main, hour=hour))
            self.run_guard(platform)
            self.assertEqual(platform.labels, {READY}, "E3: ready, and no round is counted")
            self.assert_does_not_say_moved("E3", platform)


class StaysTests(CardCase):
    def test_s1_a_push_takes_the_label_off(self):
        platform = self.after_a_run(PUSHED, MAIN_1, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("S1", platform)

    def test_s1_checks_that_failed_keep_it_off(self):
        failed = [*REQUIRED[1:], REQUIRED[0] | {"conclusion": "failure"}]
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)], [READY], checks=failed)
        self.assert_not_ready("S1", platform)

    def test_s2_a_pull_request_that_was_not_ready_hears_nothing(self):
        for reviews, labels in (([], set()), ([changes(WORK, MAIN_1, "1", 10)], {"loop:round-1"})):
            platform = self.after_a_run(WORK, MAIN_2, reviews)
            self.assertEqual((platform.labels, platform.comments), (labels, []), "S2")

    def test_s2_a_persons_own_pull_request_hears_nothing(self):
        platform = self.after_a_run(WORK, MAIN_2, [], author="somebody", body="My own change.")
        self.assertEqual(platform.writes, [], "S2")

    def test_s1_any_other_write_fails_the_test(self):
        for method, path in (
            ("PUT", "pulls/500/merge"),
            ("PUT", "pulls/500/update-branch"),
            ("POST", "pulls/500/reviews"),
            ("DELETE", "issues/comments/1"),
        ):
            with self.assertRaisesRegex(AssertionError, f"S1: .* {method} {path}"):
                Platform(WORK, MAIN_1, []).call(method, path, {})


if __name__ == "__main__":
    unittest.main()
