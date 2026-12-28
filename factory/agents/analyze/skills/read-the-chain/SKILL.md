---
name: read-the-chain
description: How to work out the order of several Alteryx workflows that form one process, and what each one hands to the next. Use first, before looking at single tools.
---

# Read the chain

Several workflows form one process when one writes something another reads. The plan must cover the process,
not the files one by one.

## Steps

1. For each workflow list what it reads and what it writes: database tables, files, and anything else. Use only
   the steps that are switched on. The inventory gives these lists and the links it found.
2. A workflow depends on another when it reads a table or file the other writes. Put the workflows in that order.
   Compare the order with what the notes say. If they differ, the files decide. Say that they differ.
3. Sort everything that is read or written into three groups:
   - **Sources**: read, but written by no workflow in the set. Say who owns each one if the notes tell you:
     a database table, or a file a person keeps by hand.
   - **Hand-overs**: written by one workflow and read by the next. A staging table or a file between two
     workflows exists only because the work was split into files. Say so for each one.
   - **Results**: written and not read by any other workflow in the set. These are what the business receives.
4. For every write, note how it writes: replace everything, add to what is there, or create new. A run that adds
   rows behaves differently on a second run than one that replaces them.
5. Note where each part of the work runs: inside the database, or inside Alteryx after the data was pulled out.
   The point where data leaves the database matters, because the rules of comparison, sorting and empty values
   change at that point.
6. Note what a person does by hand around the run: changes a date, moves a file, runs the workflows in order.
   Every such act is something the new pipeline has to do by itself or take as an input.

## Result

A short table: order, workflow, reads, writes, hands over to, through what. Then the list of sources, hand-overs
and results. Then the list of things done by hand.

## Watch for

- A link the inventory did not find: two workflows that use the same thing under names that differ only in
  upper and lower case, in a folder path, or in a file ending.
- A workflow that reads something no workflow writes and the notes do not mention. It is a source nobody has
  described. Put it under open questions.
- A result that nobody seems to use. Ask before dropping it.
