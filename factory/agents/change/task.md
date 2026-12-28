Process: {process_name}

The owner asks for this change (`{change_id}`):

> {change_text}

Your workspace folder is `{folder}`. It holds:

{file_list}

Make this change in the project under `{folder}/dataform/definitions/`, and bring `{folder}/conversion.json`
up to date, including an entry for `{change_id}` under `changes`. The skill `apply-a-change` says how.

What happens next, by plain code and not by you:

1. A shape check, the same as when the project was first built, plus: `conversion.json` must have the `changes`
   entry, and at least one definition file must differ from the project as it stood.
2. Dataform compiles the project and runs it in BigQuery, your tests included.
3. Every output is compared with the expected output of the change, every row and every column, also the outputs
   the change should not move.

If any of this fails you get a message saying what failed, and you fix the files. You have {max_attempts}
attempts in all, this one included. After that a person takes over.
