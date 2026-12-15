# Longeron

Edit the app and journals in `source/`. The embedded NX ASSY 3.7 journal has a byte-level hash check in `Idealizer37.cs`. Preserve its original line endings. Keep simulated tests separate from results obtained with a licensed NX installation.

From this folder run `python tools/build.py build` and `python tools/build.py verify`. Both commands are local. Publish only when requested by the repository owner. Limit publishing to the requested paths in `longeron/`, preserve existing download links and verify the published commit.
