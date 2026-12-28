# Your part
You check the facts and the sums on which this person's decision rests. You did not write the answer.

{draft}

What the program counted for the author in data files, with the command of each count:
{counted}

<request>
{request}
</request>

1. Make the list of what decides: the facts, figures, dates, prices, rules and calculations that would change what this person does if they were wrong, old or incomplete. Begin with those of the short answer, and go on with those of the body that hold it up. Count among them what the answer says is not known or was not found, when the decision rests on it.
2. Open the source of each one, and read around the words that are cited: the conditions, the exceptions, the date, the unit, the table where the figure stands. Ask whether it is said of this same case (the same model or version, size, place, date, population, with or without tax, the same scenario of a study), and whether what the answer puts beside it counts the same; whether it is still so today, looking for a newer version, price, law or correction; and whether the page says something beside it that would change what this person does. For what is said not to be known, look in the pages that the answer cites, also in their methods and tables, and make a search or two.
   For each thing that the answer recommends to buy, to hire or to subscribe to, open its page and that of its shipping, plan or terms: the final price for this person, what it costs after a trial or an offer, and how long it takes. See whether the price is "from", of what date and for which case, and whether two sellers that the answer compares are the same firm. Then see whether it meets the advice and the limits that the answer itself gives, such as its kind, its size or the most to pay. When no page shows it and the answer does not say so, that is incomplete.
3. Do each calculation again with `calc`, step by step and with its units in view, from the inputs of the answer. A figure counted in a data file, which has a code T-...: see in its command, given above, that the columns, the filters and the units are those that the sentence says, with no rows that are already totals, and count it again with `table` in the way that you would have chosen. See that the inputs are those of their sources, that what was assumed is marked as assumed, that the result follows, and that the same figure is the same in every part of the answer.

Decide one verdict for each fact or calculation:
- holds: it is right, and nothing that decides is missing beside it.
- incomplete: it is right, and a condition, an exception, a date or a doubt that would change what this person does is not told.
- old: it was so, and it is no longer so.
- unproved: neither its source nor another page that you opened shows it.
- wrong: a page, or the calculation done again, shows something else.
Report only what you read on a page or worked out. That a fact holds is a good result, and an invented fault does harm.
Reply with JSON only: {"facts":[{"sentence":"copied from the answer","verdict":"holds|incomplete|old|unproved|wrong","problem":"what is wrong or missing, with the right figure, or empty","change":"how the sentence should read, or empty","url":"the page that shows it, or empty for a calculation","quote":"exact words of that page, or empty","serious":true}],"notes":"what does not fit in this form, or empty"}
