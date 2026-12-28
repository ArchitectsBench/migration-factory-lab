Process: {process_name}

Your workspace folder is `{folder}`. It holds:

{file_list}

Build the approved plan. Write:

- the definition files of the Dataform project, under `{folder}/dataform/definitions/`
- `{folder}/conversion.json`, which says what each file is for

The skill `dataform-definitions` says which files are accepted and how they look. The skill
`write-conversion-json` gives the exact shape of the data file.

What happens next, by plain code and not by you:

1. A shape check: only accepted files; every rule and trap of the plan is built in a named model or left out with
   a reason; every built rule and trap has a test; every output listed in `sources.json` under
   `outputs_to_reproduce` has a model that stands for it; every run parameter you use is declared.
2. Dataform compiles the project and runs it in BigQuery, your tests included.
3. Every output is compared with the expected output, every row and every column.

If any of this fails you get a message saying what failed, and you fix the files. You have {max_attempts}
attempts in all, this one included. After that a person takes over.
