# Triangulate

Version 1.0.1. Triangulate answers one question with research on the web. It reads the pages itself, gives a link beside each fact, and then a program checks the links and the quotes in its list of sources.

You write a question in a text file. Claude searches, reads and writes the answer. You get the answer and a record of what was checked.

## What it does and what it does not do

It does:

- search the open web and about 25 connected sources: studies, laws, official statistics, software and its faults, recalls of products, trade between countries, two shops;
- open the pages, PDF files and tables of data that it cites, and count in those tables;
- check by program that each cited page opens and that each quote in the list of sources is on its page, and ask the author once to repair what fails;
- say in `checks.md` what failed, what could not be read and what it cost.

It does not:

- check words that the answer quotes only in its text, outside the list of sources;
- check by program that a page *supports* what is said beside it. The simple mode checks links and the quotes in the list, not reasoning. `--review` has other agents judge that;
- pass logins, payments, CAPTCHAs or refusals of a site;
- replace a professional. Read the sources before you decide something important.

## What you need

- **Linux.** It was run and tested only there. It uses functions that Windows does not have. macOS was never tried.
- **Python 3.** It was tested only with 3.14; an older one may fail. No package is needed.
- **Claude Code**, the command `claude`, version 2.1.299 or later, with your session started in it. Tried with 2.1.358. The program uses a setting that older versions ignore: with it, a file name written after `@`, in a page or in your request, is only text, and that file is not added to what Claude reads. The program uses the model `claude-opus-5-6`, so your account must have it.
- **`pdftotext`**, to read PDF files. Without it the rest works, and PDF files are told as not read.

The program does not run in a container. Only `pdftotext` runs in a sandbox of its own, when the system has `bwrap`. The agents are limited by Claude Code's own permissions and by a hook (`program/guard.py`): they can search the web, launch helpers and run `program/web.py`, and nothing else.

## Install

On Debian or Ubuntu; in another system, install the same programs its own way.

1. Install the programs: `sudo apt install git python3 poppler-utils` (`pdftotext` comes in `poppler-utils`).
2. Install Claude Code as its page says: https://code.claude.com/docs
3. Run `claude` once, start your session, and leave with `/exit`.
4. Get this folder: `git clone <address of this repository> triangulate`, then `cd triangulate`. Its whole path may have only letters without accents, digits and `. _ - ~ + @`: no spaces.
5. Check it, free and without network: `python3 tests/run_all.py`. The last line must say `all pass`.
6. If you want, check it with a short real session, which costs a little: `python3 triangulate.py probe`. Near the end it says `ALL WORKED`, or what did not.

The program removes the variables that begin with `ANTHROPIC_` and `CLAUDE` before it starts `claude`, so a key given in `ANTHROPIC_API_KEY` is not used: start your session in Claude Code.

## Ask for a research

Write the question in a text file outside this folder. Say what you want to decide, what the answer must cover and how long it should be. For example, `~/green-roofs.txt`:

    Question: how much do green roofs lower the temperature inside a building in summer?
    I have to decide whether to put one on a two-storey school in a city with dry summers.
    Cover: the size of the effect and where it was measured; the cost of building and keeping one;
    what else gives a similar effect for less money; what is not known.
    Begin with a short answer. At most 1,200 words. Answer in English.

Then:

    python3 triangulate.py go --request ~/green-roofs.txt

**For an answer in another language, ask for it in the request** ("Answer in Portuguese"), and add `--language pt`: that option (`en`, `es`, `pt` or `fr`) is only for the few notices that the program itself adds.

It takes from about 7 to 20 minutes, or more. Ctrl+C stops it. If it stops, or your usage limit is reached, the same command goes on from where it was. If you change the request, the same command begins a new research. `--folder <folder>` keeps the research in another place: a new or an empty folder, outside this one. Do not give a folder that you use for something else: the program writes rules there that would also bind your own sessions of Claude Code, so it refuses it.

## Where the answer is

The last lines on the screen say it. Without `--folder` it is in `~/triangulate-research/green-roofs/tmp/triangulate/<date and time>/`:

| File | What it holds |
|---|---|
| `report.md` | the answer, with its links and the list of sources with their quotes |
| `checks.md` | what was checked, and what failed |
| `run-report.json` | cost, time, models and sources, for other programs |
| `pages/`, `tables/` | the text of each page and the files of data that were read |

How to read `checks.md`:

- **Links** and **Quotes of the list of sources compared**: how much the check could see. If it says that no list of sources was recognised, no quote was checked.
- **NOT DONE** names a step that failed; the last lines on the screen name it too. The answer was delivered without it. If the last check did not run, the same command tries it again, without cost.
- **Places that failed, and what the author did**: links or quotes that the check rejected, and their repair.
- **Changes made by the program**: what it had to mark or correct. A quote that is nearly that of the page is replaced by the page's own words. "(I could not open this page)" after a link means that nobody could check it; "(quote withdrawn: not on the page)" means that the quote was not there, or only in a folded part of the page. Trust those places less.
- **Cited addresses that the author did not read with the program**: the check opened them afterwards. The author may have known them only from a search.
- **Note**: among others, images and tags that the program took out of the answer, because a viewer would load them by itself.
- **Pages that could not be read**: sites that refused. What they say may be missing from the answer.
- **Archived copies that the answer cites**: old copies of pages, with their date.
- **Cost and time**.

"None." everywhere means that the links and the quotes that were compared are in order. It does not mean that the answer is right.

## Simple mode and review

| | Simple (nothing to add) | `--review` |
|---|---|---|
| Who works | one author, with helpers if it wants | also two agents that search the sources, three kinds of checker, and a correction |
| Last check of links and of the quotes in the list of sources | yes | yes |
| Other agents judge the answer | no | yes |
| Cost and time | lower | higher |

`--review --no-scouts` leaves out the two agents that search. A research goes on in the mode in which it began.

## What it costs

There is no limit of money: only of time for each step. Three researches of the simple mode, on wide questions, cost **about 3, 13 and 28 USD** at the list prices of the model, in 7 to 20 minutes. Three are too few to promise yours. With a subscription you do not pay that amount: it uses up part of your plan's allowance. `--review` costs more: the estimate is 14 to 45 USD, not measured. The cost of each research is at the end of its `checks.md`.

## Optional keys

It works without any. If you have one, give it in the terminal from which you start the research. **Never write it in a file of this folder.**

    export OPENALEX_API_KEY=...            more searches of OpenAlex (studies)
    export TRIANGULATE_GITHUB_TOKEN=...    more searches of GitHub; a token without permissions is enough

A key goes only to its own service.

**SearXNG**, also optional, adds one small general index from a program in your computer. Without it, that source is not in the list, and nothing else changes. `searxng/README.md` says how to install it.

## Limits and known problems

- **It was not shown to be better than plain Claude.** Compared with Claude Code without this program, there was no clear win. What it adds for certain is the record: which pages were opened, which quotes are on them, what was refused.
- **Shops refuse programs.** Amazon in the United States and the United Kingdom and the search of Made-in-China refused and are switched off; Alibaba answered with a CAPTCHA. Amazon Australia and AliExpress worked, and may stop any day. The prices are those shown to a visitor from your country, and may lack the shipping.
- **No source gives real sales** of a product or of a shop. What there is are signs, such as numbers of ratings.
- Some lists are short: Australia's recalls are the latest 100, and the European Union's those of the latest 8 weeks.
- Many sites refuse programs. The answer may miss what they hold.
- A page that says something false in clear words is quoted correctly all the same.
- The names of the models and their prices are written in `program/research.py`, and will grow old.

## Privacy: what leaves your computer

- Your request, the pages that are read and the answer go to Anthropic, as in any session of Claude Code.
- The words of the searches go to Claude's web search and to the sources. They come from your question: do not write in it what must stay secret. The agents are told not to put data of your request into an address, but no program can guarantee it.
- Each site that is opened sees your internet address and the name `Research-Tool/1.0.1 (automated reader)`. Your name and mail are not sent.
- Everything read stays in your computer: in the folder of the research, and in the copy of each session that Claude Code keeps under `~/.claude/projects/`. If you delete the research, delete that too. It holds texts of others: do not publish it whole.

## The rule on blocks

What is open is read, and each page is asked for once, at a slow pace. **What is blocked is left**: a login, a payment, a CAPTCHA, a refusal or a "too many requests" is written down and never got around: no disguise, no other address of the page, no archived copy. The archive is asked only for pages that no longer exist, take too long or need a browser to be drawn. Files that ask robots to stay out (`robots.txt`) are not read, and some sites forbid programs in their terms: knowing and respecting what applies to you is up to you.

## With each AI

| | How it works | Tried |
|---|---|---|
| **Claude** (Claude Code) | whole: `triangulate.py` starts Claude, checks, repairs and records | yes, with real researches; this version, with one of the simple mode. `--review` was not tried with it |
| **ChatGPT** (Codex) | by hand: the assistant follows the same method with the commands of `program/web.py` | **no.** Only the commands, in a shell and without network |
| **Gemini** (Gemini CLI) | the same, by hand | **no.** Only the commands, in the same way |

By hand there is no automatic last check, no `checks.md`, no repair, no record of the cost and no guard on the assistant's tools: it has to follow the rules by itself. These assistants may also block the network or ask for permission for each command; how to allow it is in their own documentation.

Each assistant reads its own file (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`), and the three send it to one text, `INSTRUCTIONS.md`. Open the assistant in this folder and ask it for a research.

## What is in this folder

    triangulate.py     the command
    program/           the program: research.py (steps), answer.py (checks), web.py (pages and sources), guard.py (what agents may do)
    program/prompts/   what each agent is told
    program/lib/       reading of pages, network, one file for each connected source
    program/data/      list of sources and their limits, excluded sites, signs of texts aimed at AI programs
    searxng/           optional search service
    tests/             run_all.py runs them all, without network

Credits and terms of the sources: `CREDITS.md`.

This project has no licence yet: nobody but its owner may copy or use it until one is chosen.
