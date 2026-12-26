# SearXNG, optional

A program that asks other search engines and gives their results in one form. With it, Triangulate has one more source: `searxng-mwmbl`, a small general index. Without it nothing else changes: the source is simply not in the list.

It is a small help, and a research does not need it: in a trial, about 6 in 10 of its results were of use.

## Install

You need `git`, `python3-venv` on Debian or Ubuntu, and about 200 MB. It was installed only with Python 3.14.4 on Linux; `requirements.txt` holds exact versions, which may not exist for another Python. In this folder:

    git init src
    git -C src remote add origin https://github.com/searxng/searxng.git
    git -C src fetch --depth 1 origin 83df62b08fba75f8bc54de31e44a105291cbd125
    git -C src checkout -B master FETCH_HEAD
    python3 -m venv venv
    venv/bin/pip install --no-deps -r requirements.txt
    venv/bin/pip install --no-deps --no-build-isolation --use-pep517 -e src

## Use

Tell Triangulate where it is, in the terminal from which you start the research. `<folder>` is the whole path of this folder:

    export TRIANGULATE_SEARXNG_URL=http://127.0.0.1:8888
    export TRIANGULATE_SEARXNG_START="<folder>/venv/bin/python -B <folder>/start.py --idle 900"

The first search starts it, and it turns itself off after 15 minutes without a request. To start or stop it by hand, run `start.py` or `stop.py` with `venv/bin/python -B`.

**Always start it with `start.py`.** SearXNG by itself makes its requests look like the Chrome browser; `start.py` turns that off, so that it asks under its own name, and it respects for 30 days an engine that refused. Do not switch on engines that pass a CAPTCHA or a bot check: it breaks the rule on blocks of this project.

`openaire` is loaded too, but Triangulate does not use it: `OFF` in `program/commerce.py` names it.
