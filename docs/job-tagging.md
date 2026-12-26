# Job tags

The jobs refresh and the catalog publisher both run the shared tag pipeline.
It considers jobs after admission. Tagging never determines eligibility.
No external model or extra credentials are used.

## Decisions and precedence

1. Keep supported assignments, corrections, explicit reviews, exclusions and
   previously reviewed empty results. A stale correction or review goes back
   to review without a rule-based replacement.
2. For pending jobs, apply the December 26 decisions in
   `jobs/curation/reviewed-job-tags.json` only when job ID, normalized source
   hash, retained targets and assigned vocabulary meanings agree. A span is
   the field name and two Python string offsets (start inclusive, end
   exclusive) into `shared_tags.fields`. The stored decision contains no
   copy of the job description. The public assignment cites the matching
   text and the job URL. A reviewed empty result applies only to that input.
3. For remaining unassigned postings, match explicit tools and activities.
   Tool names must also match catalog candidates. Use approved identity and
   meaning hashes, not labels alone. Reject ambiguous names, negative
   statements, common employer boilerplate and trademark notices. Never
   infer domains from the employer. Preserve alternatives and leave
   requirement strength unspecified.

Automatic evidence uses `job-explicit-evidence-v1` and remains pending for
contextual review. A match is useful even if other dimensions need review.
An unsupported posting can have no tags. Search and filters can use all
three dimensions. The jobs table only displays tools with live catalog links.

## Checking a refresh

Run in a disposable checkout with the repository dependencies installed.
The first command regenerates the local jobs snapshot.

```sh
python scripts/shared_tags.py --root . --only jobs
python scripts/validate_shared_tags.py --baseline HEAD
python -m pytest tests/test_job_tagging.py tests/test_classification_review.py
```

Inspect the coverage line in the job refresh log. Pending counts include
partially tagged jobs, so check the number of pending jobs without tags
separately. Check the source text before accepting additional assignments.
Keep local review working files out of Git and do not commit regenerated
catalog artifacts. Publishing the catalog replays the decisions on the
pinned jobs dataset.
