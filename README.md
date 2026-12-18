<div align="center">

# Alcovia assistant tools

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009485?style=flat-square&logo=fastapi&logoColor=white)
![Pydantic 2](https://img.shields.io/badge/Pydantic-2-e92063?style=flat-square&logo=pydantic&logoColor=white)
![pytest](https://img.shields.io/badge/tests-301_passing-0a9edc?style=flat-square&logo=pytest&logoColor=white)

**[Run it](#run-it)** · **[How it works](#how-it-works)** · **[What I found in the data](#what-i-found-in-the-data)** · **[Main decisions](#main-decisions)** · **[Tests](#tests)**

</div>

The tool layer for the Alcovia AI assistant: an HTTP service with 8 tools that teens, parents and coaches use through the assistant. The brief is in [ASSIGNMENT.md](ASSIGNMENT.md). All decisions, with their reasons, are in [DECISIONS.md](DECISIONS.md).

## Run it

**You need:** Python 3.12.

**Set up once:**

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows. macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**Start the service (one command):**

```bash
uvicorn app.main:app              # http://127.0.0.1:8000
```

Run the tests with `pytest`. Run the linter with `ruff check .` and `ruff format --check .`

## How it works

Every `POST /tools/<name>` call goes through the same steps in [app/main.py](app/main.py):

1. **Find the tool.** An unknown tool gives `not_found`.
2. **Identify the caller.** The `caller_id` must exist for its `role`. If not, the result is `forbidden`.
3. **Validate the args.** Each tool has one Pydantic model. The same model validates the input and makes the JSON schema in `GET /tools`. Unknown args are refused.
4. **Check access.** One gate checks every student that a call reads or changes. For `reschedule_session`, the gate uses the student of the session.
5. **Run the tool.** Output fields come from an allowlist ([app/public_fields.py](app/public_fields.py)), so no other field can leave the service.

The data loads once into memory and is cleaned there. "Now" comes from `data/meta.json`. The service never uses the system clock. Each successful action is added to `actions_log.jsonl`, and later calls see the change. `POST /reset` reloads the data and clears the log.

## What I found in the data

| Data | Finding | What the service does |
| --- | --- | --- |
| Sessions | S007 and S008 use UTC. S057 is in the file two times. | Shows all times in IST. Keeps one S057. |
| Sessions | S006 is past but `scheduled`. S009 is future but `cancelled`. S068 is in the winter break. | S006 is `completed` (it has a summary). S009 is not "upcoming". S068 is `unconfirmed`, with a note. |
| Sessions | `internal_note` holds an injection text (S010) and a private family remark (S012). | No role ever gets `internal_note`. |
| Roadmaps, logs | A newer log (L057) says ST002's milestone is pending. The roadmap says `done`. | The milestone is `unconfirmed`, and a note gives both sources. |
| Roadmaps | ST015 has no roadmap. | `not_found`. An empty roadmap would falsely say "nothing left to do". |
| Logs, students | Three dates are `DD/MM/YYYY`. One id is lowercase. ST011's name is `" aarav khanna"`. | Cleaned when the data loads. |
| FAQs | F002 and F003 are old versions of F017 and F018. F020 and F021 are internal. | Only the newest version is kept. Internal FAQs go to coaches only. |

## Main decisions

1. **Privacy first.** A caller gets only their own students. "Not yours" is `forbidden`, and an id that does not exist is `not_found`. A caller with several students (a parent of two, a coach) who leaves out `student_id` gets `needs_clarification` (D4, D7, D15).
2. **The tool does not guess.** When two sources disagree, the status is `unconfirmed` and a note shows both. The tool does not choose (D6).
3. **Actions follow the FAQ rules strictly.** A reschedule needs 12 hours' notice for the old and the new time, and a student can make at most 3 a month. Times in the winter break and clashes with the student's or the mentor's other sessions are refused. Assumptions: a time without a zone is IST, a session starts between 08:00 and 21:00, and a session moves at most 30 days from its booked time (D12).
4. **The FAQ search gives no answer rather than a wrong answer.** An entry must cover the rare words of the question. "How much does the programme cost?" gives an empty list, because no FAQ gives the fee (D10).
5. **A rule refusal is not an access refusal.** A broken rule gives `invalid_request`, and the message names the rule. `forbidden` always means "not your student" (D13).

These are the 5 most important decisions. [DECISIONS.md](DECISIONS.md) has all 15, each with its context, the options I compared and the trade-off.

## Tests

The tests show what "correct" means. Most cases come from the messy parts of the data and from ways a tricked model could misuse a tool.

| File | Tests | What it checks |
| --- | --- | --- |
| [test_privacy.py](tests/test_privacy.py) | 85 | Each role's scope, wrong roles, other families' students, hidden fields, internal FAQs, `needs_clarification` |
| [test_read_tools.py](tests/test_read_tools.py) | 83 | Correct answers from the messy data: UTC times, duplicates, conflicts, date formats, FAQ matching |
| [test_actions.py](tests/test_actions.py) | 105 | Every reschedule rule, the action log, reset, duplicate tasks and feedback, input limits |
| [test_contract.py](tests/test_contract.py) | 28 | The 8 sample calls (exact match), `GET /tools`, the error format, bad request bodies |

## Project structure

```
app/
  main.py           HTTP routes, the access gate, the error format
  tools.py          the 8 tools: argument models, descriptions, handlers
  policy.py         access and programme rules
  public_fields.py  the only fields that can leave the service
  store.py          loads and cleans the data, writes the action log
  faq_search.py     FAQ matching
  errors.py         the one error type
tests/              301 tests
DECISIONS.md        all data findings and decisions, with reasons
```
