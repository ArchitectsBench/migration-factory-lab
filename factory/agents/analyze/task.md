Process: {process_name}

Your workspace folder is `{folder}`. It holds:

{file_list}

Write these two files, and no others:

- `{folder}/plan.md` the plan as a document for people.
- `{folder}/plan.json` the same plan as data.

The skill `write-the-plan` gives the sections of the document and the exact shape of the data. Both files must
say the same thing. The data file is checked by plain code: every tool in the inventory must have exactly one
entry in `tool_coverage`, and every entry of `typed_values` in the inventory must have an entry in the plan.

This is the inventory (the same content is in `{folder}/inventory.json`):

```json
{inventory_json}
```
