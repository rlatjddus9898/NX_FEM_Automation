# Panel Lab

Edit the application and NX journal in `source/`. Build and verify locally from this folder with `python3 tools/build.py build` and `python3 tools/build.py verify`. Keep the Siemens NX validation status separate from independent self-tests.

Keep all changes local unless the user explicitly requests a GitHub upload for that revision. Editing, building, testing or committing is not permission to upload. Do not start automatic publishing or a file watcher. On an explicit upload request, limit the change to the requested files under `panel/`, protect unrelated folders and verify the published commit.
