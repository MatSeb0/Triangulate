# Triangulate

Version 2.0.2. Triangulate answers one question with research on the web. It reads the pages itself and gives a link beside each fact. Other agents, who did not write the answer, try to find what is wrong or missing in it. Then a program checks the links and the quotes in its list of sources.

You write a question in a text file. Claude searches, reads, writes and corrects the answer. You get the answer and a record of what was checked.

## What it does and what it does not do

It does:

- search the open web with three search engines, and about 40 connected sources: studies, laws, official statistics, software and its faults, what people tell on Bluesky, Mastodon, Lemmy and forums of Japan and Korea, complaints on cars and medical devices, recalls of products, trade between countries, two shops;
- open the pages, PDF files and tables of data that it cites, and count in those tables;
- have the answer reviewed by agents who did not write it: the facts and sums that decide, what is missing, and what the author had read and did not use;
- check by program that each cited page opens and that each quote in the list of sources is on its page (or, of a site that refuses programs, in what a search engine gave of it, and then it says so), and ask the author once to repair what fails;
- say in `checks.md` what failed, what could not be read and what it cost.

It does not:

- check words that the answer quotes only in its text, outside the list of sources;
- check by program that a page *supports* what is said beside it. Another agent judges that, only for the facts that decide, and it can be wrong;
- pass logins, payments, CAPTCHAs or refusals of a site;
- replace a professional. Read the sources before you decide something important.

## What you need

| | | Without it |
|---|---|---|
| Linux, Python 3, Claude Code with a paid plan or credit | **needed** | it does not run |
| `pdftotext` | advised | PDF files are told as not read |
| `bwrap` | advised | `pdftotext` runs without a sandbox |
| Keys of other services | optional, **none is needed** | fewer searches, and four sources are not in the list: see "Optional keys" |
| SearXNG | optional | one small index less |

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
6. If you have keys of other services, load them now, or any other day: "Optional keys" says which there are, where each one is made and where it goes. You can skip this.
7. If you want, check it with a short real session, which costs a little: `python3 triangulate.py probe`. Near the end it says `ALL WORKED`, or what did not.

The program removes the variables that begin with `ANTHROPIC_` and `CLAUDE` before it starts `claude`, so a key given in `ANTHROPIC_API_KEY` is not used: start your session in Claude Code.

## Ask for a research

Write the question in a text file outside this folder. Say what you want to decide, what the answer must cover and how long it should be. For example, `~/green-roofs.txt`:

    Question: how much do green roofs lower the temperature inside a building in summer?
    I have to decide whether to put one on a two-storey school in a city with dry summers.
    Cover: the size of the effect and where it was measured; the cost of building and keeping one;
    what else gives a similar effect for less money; what is not known.
    Begin with a short answer. At most 1,200 words. Answer in English.

**The next command spends money, or part of your plan's allowance, as soon as you give it: about 50 USD for a wide question.** The last three cost 62, 57 and 38, and there is no limit: see "What it costs". Then:

    python3 triangulate.py go --request ~/green-roofs.txt

**For an answer in another language, ask for it in the request** ("Answer in Portuguese"), and add `--language pt`: that option (`en`, `es`, `pt` or `fr`) is only for the few notices that the program itself adds.

It takes about half an hour to an hour, or more, which is an estimate too. Ctrl+C stops it. If it stops, because your usage limit is reached, your login expired, your credit ran out or Claude's service is down, the same command goes on from where it was once that is solved. Only what an earlier version of the program left unfinished begins again, at its whole cost, and the screen says so.

The same request gives the answer that it already has: to research it again, give another folder. If you change the request, the same command begins a new research. `--folder <folder>` keeps the research in another place: a new or an empty folder, outside this one. Do not give a folder that you use for something else: the program writes rules there that would also bind your own sessions of Claude Code, so it refuses it.

## Where the answer is

The last lines on the screen say it. Without `--folder` it is in `~/triangulate-research/green-roofs/tmp/triangulate/<date and time>/`:

| File | What it holds |
|---|---|
| `report.md` | the answer, with its links and the list of sources with their quotes |
| `checks.md` | what was checked, and what failed |
| `run-report.json` | cost, time, models and sources, for other programs |
| `pages/`, `tables/` | the text of each page and the files of data that were read |

How to read `checks.md`:

- **Links** and **Quotes of the list of sources compared**: how much the program's check could see. If it says that no list of sources was recognised, no quote was checked.
- **What was judged**: the facts and sums that decide, which another agent looked at again, and what it said of them. No agent compares every sentence with its source.
- **Objections and replies**: what each reviewer objected, and what the author did with it. S-001 and the like are sentences of the draft, `draft.md`, told by their first words. The reviewers are `program` (the program itself), `facts` (the facts and sums that decide), `gaps` (what is missing) and `left out` (what the author had read and did not use).
- **NOT DONE** names a step that failed; the last lines on the screen name it too. The answer was delivered without it. If the last check did not run, the same command tries it again, without cost.
- **Second look: at the corrected answer**: what three readers said of it, and each change that the author made for it. `lost` is what the draft told and the correction forgot, `parts compared` where the answer contradicts itself, `half mended` an objection that the correction met only in part, and `as the person` what the person who asked could not use. `program` names the figures that neither the linked page nor a sum shows.
- **Places that failed after the correction, and what the author did**: links or quotes that the check rejected, and their repair.
- **Connected sources**: what was asked of each one, and how many of its results were read, did not open and were cited.
- **Kinds of place that the helpers searched**: shops, people, studies and official records. One without a helper may still have been searched by the author.
- **Changes made by the program**: what it had to mark or correct. A quote that is nearly that of the page is replaced by the page's own words. "(I could not open this page)" after a link means that nobody could check it; "(quote withdrawn: not on the page)" means that the quote was not there, or only in a folded part of the page. "(read through a search engine, not on the page)", in full the first time and then "(via a search engine)", means that the site refuses programs and only an extract was read; "(quote withdrawn: not in what a search engine gave of the page)", that the quote was not in that extract. Trust those places less.
- **Cited addresses that the author did not read with the program**: the check opened them afterwards. The author may have known them only from a search.
- **Note**: among others, images and tags that the program took out of the answer, because a viewer would load them by itself.
- **Links to the front page, a search or a category** of a shop, where a product was expected.
- **Counted in data files**: each count that was made, with its command. It says so when a reviewer made it and not the author.
- **Pages that refuse programs, of which only the extract of a search engine was read**: what the rest of each page says is not known.
- **Pages that could not be read**: sites that refused. What they say may be missing from the answer.
- **Archived copies that the answer cites**: old copies of pages, with their date.
- **Data of YouTube, to be deleted**: only when you gave its key. Its terms let nobody keep what its interface gives for more than 30 days, and here is the date and what to delete. The program deletes nothing by itself: it reminds you when you start another research.
- **Notes of the reviewers**: what they wrote apart from their objections.
- **Cost and time**.

"None." in the places that failed and in the changes means that the links and the quotes that were compared are in order. It does not mean that the answer is right.

## How it works

There is one method, for every question:

1. The author, a session of Claude, lists what has to be answered and chooses which connected sources to search first. Another agent, who will not write, makes its own list. The program makes those searches.
2. The author researches and writes a draft. It shares out the search among helpers by kind of place: shops, people who tell their experience, studies, and official records. It launches those that the question needs.
3. Agents who did not write it look for faults, each one apart from the others: in the facts and sums that decide, in what is missing, and in all that the author had read and did not use.
4. The author answers each objection and corrects the answer.
5. The correction is almost a new text, so three agents read it whole: one compares it with the draft and says what was lost on the way, one compares its parts with one another, and one reads it in the place of the person who asked. The author answers them with small changes. No agent compares the new sentences with their sources: only the program sees their links, quotes and figures.
6. The program compares the links and the quotes in the list of sources with the pages. The author repairs once what fails, and the program marks what still fails.

If another step than the author's research fails, the answer is delivered without it, and `checks.md` says which one. Without that research there is no answer: the same command tries it again. But when it is Claude's service that does not answer, or your connection with it, the program stops after the draft and the same command does that step later. Only a step that has stopped it three times, the first one a day ago or more, while the service answers other questions, is left out; the correction never is.

## What it costs

There is no limit of money: only of time for each step. A wide question may cost about 50 USD at the list prices of the model, and a narrow one less. That comes from five real researches with this method, all on wide questions: 65, 59, 62, 57 and 38 USD, in half an hour to three quarters. The first two had three kinds of reviewers more, which were taken out. About half goes to the author and its helpers, who open hundreds of pages. With a subscription you do not pay that amount: it uses up part of your plan's allowance. The cost of each research is at the end of its `checks.md`.

## Optional keys

**It works without any.** Each one adds searches or a source. All six are free, and none asked for a card on the pages read on 28 December 2026; look at it again when you make yours.

| Key | What it adds | Without it | Where it is made |
|---|---|---|---|
| `KEENABLE_API_KEY` | more searches of the whole web, also of what people write on sites that refuse programs | it searches with a limit for each hour | https://app.keenable.ai/signup |
| `OPENALEX_API_KEY` | more searches of studies | it searches, with a smaller daily allowance | https://openalex.org/settings/api-key |
| `TRIANGULATE_GITHUB_TOKEN` | more searches of software and of its faults | it searches, with a smaller allowance | https://github.com/settings/personal-access-tokens/new (public repositories only, no permission added) |
| `DATA_GOV_API_KEY` | laws, bills, reports and court decisions of the United States, and the comments sent to its agencies | those two sources are not in the list | https://api.data.gov/signup/ |
| `MEDIACLOUD_API_KEY` | the press of some 60 countries, for research that is not commercial | that source is not in the list | https://search.mediacloud.org/sign-up |
| `YOUTUBE_API_KEY` | search of videos, and their comments. **It has conditions: read below** | videos are not searched; the public page of one that turns up is read as any other | https://console.cloud.google.com/apis/credentials, with "YouTube Data API v3" enabled in the project |

**How to load them.** Never write one in a file of this folder. Make a file of your own that only you may read (one that others can read is not used, and the program says so when it starts):

    mkdir -p ~/.config/triangulate
    touch ~/.config/triangulate/keys.env
    chmod 600 ~/.config/triangulate/keys.env

Open it with a text editor and write a line for each key that you have, and none for the others:

    KEENABLE_API_KEY=your-key
    OPENALEX_API_KEY=your-key

Nothing else is needed: the next research takes them. Or give them in the terminal from which you start it, with `export`. A key given empty there, as `MEDIACLOUD_API_KEY=`, is switched off for that research. A key goes only to its own service. No key of Claude goes here: Claude Code uses your session.

**The conditions of YouTube's key.** Who uses it accepts YouTube's terms (https://www.youtube.com/t/terms) and those of its interface (https://developers.google.com/youtube/terms/developer-policies). So, with the key, its pages are never opened: its videos are read only through the interface, which does not give what is said in them. And what it gives may be kept for 30 days at most: `checks.md` says what to delete and by which day, and you have to do it. If that does not suit you, leave this key out.

**SearXNG**, also optional, adds one small general index from a program in your computer. Without it, that source is not in the list, and nothing else changes. `searxng/README.md` says how to install it.

## Limits and known problems

- **What was measured is little.** Two blind judges, which are AI models, preferred its answer to that of version 1.0.1 on two questions of two, at some three and nine times the cost; on the first, it was the best of three answers of this method. It was not compared with Claude Code without this program; earlier versions were, with no clear win. What it adds for certain is the record: which pages were opened, which quotes are on them, what was refused.
- **Reddit refuses programs,** and its pages are not opened. What its users write is read only in the extracts that the search engines Keenable and Parallel give, and the answer says so. Discord is read only where a community publishes its messages on the web. Of TikTok, Instagram, Threads, Facebook and X, only the public posts that open without an account, usually without their replies.
- **Shops refuse programs.** Amazon in the United States and the United Kingdom and the search of Made-in-China refused and are switched off; Alibaba answered with a CAPTCHA. Amazon Australia and AliExpress worked, and may stop any day. The prices are those shown to a visitor from your country, and may lack the shipping.
- **No source gives real sales** of a product or of a shop. What there is are signs, such as numbers of ratings.
- Some lists are short: Australia's recalls are the latest 100, and the European Union's those of the latest 8 weeks.
- Many sites refuse programs. The answer may miss what they hold.
- A page that says something false in clear words is quoted correctly all the same.
- The names of the models and their prices are written in `program/research.py`, and will grow old.

## Privacy: what leaves your computer

- Your request, the pages that are read and the answer go to Anthropic, as in any session of Claude Code.
- The words of the searches go to Claude's web search, to the search engines Keenable and Parallel, which keep them, and to the other sources. They come from your question: do not write in it what must stay secret. The agents are told not to put data of your request into an address, but no program can guarantee it.
- Each site that is opened sees your internet address and the name `Research-Tool/2.0.2 (automated reader)`. Your name and mail are not sent.
- Everything read stays in your computer: in the folder of the research, and in the copy of each session that Claude Code keeps under `~/.claude/projects/`. If you delete the research, delete that too. It holds texts of others: do not publish it whole.

## The rule on blocks

What is open is read, and each page is asked for once, at a slow pace. **A block is never passed**: a login, a payment, a CAPTCHA, a refusal or a "too many requests" is written down and never got around: no disguise, no mirror, no archived copy, no other address of the same page. Pages whose text is for whoever pays are read only up to where the payment begins, and stay closed when that place cannot be told; pirate sites and unofficial fronts of the networks are not opened. Only three other ways are used. Two are opened by whoever publishes: the interface that a site offers to programs without an account (PubMed, Europe PMC, Stack Exchange, posts of X and of Bluesky, the laws in EUR-Lex, and with a key the videos of YouTube, whose pages are then never opened), and the free copies of a study that its author, its journal or an official archive publish, as the open index OpenAlex lists them. The third: when a site refuses programs, as Reddit does, but asks people for no login or payment, the extract of the page that a connected search engine gives, and the answer says that it was read so. The site itself is not asked again. The archive is asked only for pages that no longer exist, take too long, are out of service or need a browser to be drawn; and not for a post when its network did not answer whether it is open. Files that ask robots to stay out (`robots.txt`) are not read, and some sites forbid programs in their terms, among them TikTok, Instagram, Facebook and Threads: knowing and respecting what applies to you is up to you.

## With each AI

| | How it works | Tried |
|---|---|---|
| **Claude** (Claude Code) | whole: `triangulate.py` starts Claude, has the answer reviewed, checks, repairs and records | five real researches with this method, while it was being made |
| **ChatGPT** (Codex) | by hand: the assistant follows the same method with the commands of `program/web.py` | **no.** Only the commands, in a shell and without network |
| **Gemini** (Gemini CLI) | the same, by hand | **no.** Only the commands, in the same way |

By hand there is no automatic last check, no `checks.md`, no repair, no record of the cost and no guard on the assistant's tools: it has to follow the rules by itself. If it cannot launch other agents, it reviews its own draft, which finds less. These assistants may also block the network or ask for permission for each command; how to allow it is in their own documentation.

Each assistant reads its own file (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`), and the three send it to one text, `INSTRUCTIONS.md`. Open the assistant in this folder and ask it for a research.

## What is in this folder

    triangulate.py     the command
    program/           the program: research.py (steps), answer.py (checks), shown.py (what the author had read), web.py (pages and
                       sources), guard.py (what agents may do)
    program/prompts/   what each agent is told
    program/lib/       reading of pages, network, one file for each connected source
    program/data/      list of sources and their limits, excluded sites, signs of texts aimed at AI programs
    searxng/           optional search service
    tests/             run_all.py runs them all, without network

Credits and terms of the sources: `CREDITS.md`.

This project has no licence yet: nobody but its owner may copy or use it until one is chosen.
