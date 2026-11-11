# virtuaracing_tracks

Virtua Racing Tracks extractor / web viewer.

## Considerations

### Python

Do not use async.

Never use dataclasses. Use attrs and @define, including frozen=True if relevant.

Do not use .. for relative imports (in parent folder). Use the fully qualified name in that case (*root_module*.). You can use a relative with single . if in the same folder or below.

python-box : use python box when returning dicts from funcs. When creating : Use default_box=false (this is the default so no need to add it), box_dots=True if needs to modify (while creating ; but using a dict or defaultdict is fine). Never use default_box = True. When returning create a new Box with other dict / Box with frozen_box=True (unless it does not make sense in the particular case).

Do not redirect imports (barrel) in __init__.py like with a _all_ : let the importers import directly what they need from a submodule.

When `import` a library : Always put it at the top of the file, never local to the function or local scope.

Prefer list to tuple if it is list of any length. Only use tuple for collection with well-defined length. In types : do not use Iterable unles it is a generic function. Use list as the preferred collection type: in declaration and use.

In the code, avoid the constant use of arguments by keyword when calling a function with positional arguments. Only use the keyword in that case if the argument passed is not obvious as what input to the function it represents.

For surprising code or function calls : Add a short comment to describe the reason for what is being done.

Use types for function arguments and returns. Keep them simple: they are there for autocomplete + documentation not for typechecker.

cli : use click. import all the child groups / commands in the __main__.py of the module for the entrypoint and add_command to the group. Make the __main__ module available as script in the uv manifest.

### Modification

Unless you are modifying some aspect of the program, assume that the code in unrelated part is correct. Change the tests to match, NOT THE OPPOSITE. !!!! NEVER CHANGE THE LOGIC OF SOME CODE UNRELATED TO WHAT YOU ARE DOING TO SATISFY THE TESTS !!!!! In doubt, ascertain the intention of the user first before changing the unrelated code or tests. Prefer to update the tests !!!!!

When I ask you for a modifiction inside a session, reread the files. Then if I modified a file from your version, do not revert my changes unless it has to do with I asked for.

This is not a library: do not keep compatibility with inputs from previous versions (generation of inputs and processing are done by the same version). Do not keep compatibility with the code of previous versions. If you refactor functions (or classes / constants / variables), if they change content or meaning, you do not need to keep the names. Instead, change the names so they reflect the new content.

## Update of agent documentation

Write what could be needed in later prompts in md files inside .agents-doc/ folder, with subfiles related to specific aspect. Keep that folder flat and keep the number of files small and make it easy to find what is needed with your tools (like rg).

After completing a feature, update the files in the .agents-doc/ folder with the updated project structure in stucture.md. If the project has been changed by another user and the description does not match the facts in the code and you notice it, change the documentation to match. 

Also add considerations for reference for future work + workaround + things to remember for later (like decisions, unless they are local so use comments in code in that case ; but not too many comments).

If needs be (but not usually), you can update AGENTS.md if instructions in the prompt contradicts what is laid out here.

# Constants

If a set of constants at the same level (this value or that value) use Enum type, not an upper case String value. Use upper case for the name and auto() for the values.
If one-off value (instead of raw special value in the code), a global variable (possibly local to the module file where it is used) can be used. Or a config option in the cli if it can serve as a configuration option.

# lint

After updating Python code, run linting and formatting. Always use `--fix` for `ruff check`.

```sh
ruff check --fix
ruff format
```

Fix the issues that come up.

### logging

use standard logging module

Use logger.exception when logging the errors.

Use logger.debug where it makes sense but do not overdo it.

### Examples of command

When asked for an example of running a script or a command in the project : Unless explicitly requested, use VSCode launch config format. Something like that:

```json
{
    "name": "Donwload CAMS",
    "type": "debugpy",
    "request": "launch",
    "module": "ai_predict.scripts",
    "args": [
        "download-cams",
        "simple",
        "--date",
        "2026-02-20",
        "--output-dir",
        "/Volumes/CrucialX9Pro/wanaka/maja/dtm"
    ],
    "env": {
        "COLOREDLOGS_AUTO_INSTALL": "TRUE",
    }
}
```

NOT a command line with arguments like `python -m ....` or `pixi run ....` or the script name.