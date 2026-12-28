import json, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import collect as c

def post(title, loc="New York, NY", body="", **k):
    return dict(id=k.pop("id", "gh-x-1"), title=title, company="Co", location=loc, all_locations="", url="u", body=body, **k)

class Tags(unittest.TestCase):
    def test_tracks(self):
        for title, body, want in [
            ("Senior Industrial Designer", "", "Core industrial design"),
            ("Industrial Design Intern", "", "Core industrial design"),
            ("Product Designer", "Figma, design systems, web app", None),
            ("Product Designer", "Industrial design, Rhino, furniture", "Core industrial design"),
            ("Human Factors Engineer", "", "Adjacent"), ("UX Researcher", "", "Adjacent"),
            ("Product Development Manager", "consumer products", "Way in"),
            ("Software Engineer", "industrial design", None), ("Industrial Engineer", "", None)]:
            self.assertEqual(c.track(title, body), want, title)
    def test_places(self):
        self.assertEqual(c.place(post("D")), ("NYC area", "Work mode not stated"))
        self.assertEqual(c.place(post("D", "Brooklyn, NY", "This is a hybrid role")), ("NYC area", "Hybrid"))
        self.assertEqual(c.place(post("D", "Remote, US")), ("US remote", "Remote"))
        self.assertIsNone(c.place(post("D", "Needham, MA, United States")))
        self.assertIsNone(c.place(post("D", "Austin, TX", "hybrid role")))
        self.assertIsNone(c.place(post("D", "Remote, Canada")))
        self.assertIsNone(c.place(post("D", "Remote, London, UK")))
        self.assertEqual(c.place(post("D", "Remote, Denver, CO"))[0], "US remote")
        self.assertIsNone(c.place(post("D", "Buffalo, New York")))
    def test_levels(self):
        for title, body, want in [("Industrial Design Co-op", "", "Internship"), ("Jr. Industrial Designer", "", "Junior"),
            ("Sr. Industrial Designer", "", "Senior"), ("Director of Industrial Design", "", "Director"),
            ("Industrial Designer", "3-5 years of experience", "Mid"), ("Industrial Designer", "", "Level not stated"),
            ("Design Apprentice", "", "Apprenticeship"), ("Industrial Designer, Internal Tools", "", "Level not stated")]:
            self.assertEqual(c.level(title, body)[0], want, title)
    def test_pay(self):
        self.assertEqual(c.pay_label(post("D", body="Pay: $95,000 - $120,000")), "$95,000 to $120,000 a year")
        self.assertEqual(c.pay_label(post("D", body="$95k–$120k")), "$95,000 to $120,000 a year")
        self.assertEqual(c.pay_label(post("D", body="$25 - $32 per hour")), "$25 to $32 an hour")
        self.assertIsNone(c.pay_label(post("D", body="raised $40 to $50 million")))
    def test_requirements(self):
        self.assertIn("ID or related accepted", c.requirements("Bachelor's degree in Industrial Design or related field."))
        self.assertIn("ID degree listed", c.requirements("Bachelor's degree in Industrial Design."))
    def test_nothing_dropped_for_overqualification_or_gaps(self):
        j = c.tag(post("Industrial Design Intern", body="Portfolio. Degree in Industrial Design."))
        self.assertIsNotNone(j)

class Run(unittest.TestCase):
    def test_full_run(self):
        """Feeds in each source's response shape, one board down, then a closed post."""
        gh = {"jobs": [{"id": 1, "title": "Industrial Designer", "location": {"name": "New York, NY"}, "absolute_url": "https://e/1",
              "content": "&lt;p&gt;Portfolio&lt;/p&gt;", "first_published": "2026-12-20T10:00:00-05:00", "offices": []}]}
        lv = [{"id": "a", "text": "CMF Designer", "categories": {"location": "Remote"}, "country": "US", "workplaceType": "remote",
               "hostedUrl": "https://e/2", "createdAt": 1766000000000, "lists": []}]
        ab = {"jobs": [{"id": "b", "title": "Design Researcher", "location": "New York", "jobUrl": "https://e/3", "isListed": True}]}
        ny = [{"job_id": "9", "business_title": "Urban Designer", "agency": "DEPT OF CITY PLANNING", "salary_range_from": "70000",
               "salary_range_to": "90000", "posting_date": "2026-12-01T00:00:00.000"}]
        az = {"results": [{"id": "7", "title": "Industrial Designer", "company": {"display_name": "Good"}, "location": {"display_name": "New York City, New York"},
              "redirect_url": "https://e/4", "description": "x", "created": "2026-12-20T00:00:00Z"}]}
        def fake(url):
            if "/boards/down/" in url: raise OSError("down")
            for part, d in [("greenhouse", gh), ("lever", lv), ("ashby", ab), ("cityofnewyork", ny), ("adzuna", az)]:
                if part in url: return d
        with tempfile.TemporaryDirectory() as d:
            c.ROOT, c.OUT, c.get = Path(d), Path(d) / "site/data/jobs.json", fake
            (Path(d) / "sources.json").write_text(json.dumps({"greenhouse": {"good": "Good", "down": "Down"}, "lever": {"l": "L"},
                "ashby": {"b": "B"}, "nyc_city_jobs": ["design"], "adzuna": {"calls_per_run": 1, "searches": [{"what_phrase": "a"}, {"what_phrase": "b"}]}}))
            os.environ.update(ADZUNA_APP_ID="i", ADZUNA_APP_KEY="k")
            c.main()
            out = json.loads(c.OUT.read_text())
            self.assertEqual(out["sources_failed"], ["greenhouse:down"])
            self.assertEqual(len(out["jobs"]), 4)  # Adzuna copy of the employer post is merged
            self.assertEqual(out["adzuna_cursor"], 1)
            gh["jobs"] = []; az["results"] = []
            c.main()
            ids = [j["id"] for j in json.loads(c.OUT.read_text())["jobs"]]
            self.assertNotIn("gh-good-1", ids)
        for k in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY"): os.environ.pop(k)

if __name__ == "__main__":
    unittest.main()
