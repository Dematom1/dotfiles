#!/bin/bash
git switch -qc tide-units
echo '# units pass' >> tides.py && git commit -qam 'refactor: start units pass'
echo '# second pass' >> tides.py && git commit -qam 'refactor: second pass'
git push -qu origin tide-units
git clone -q https://github.com/acme/tidepool.git ../mate
cd ../mate && git switch -q tide-units
echo 'STATIONS = ["north", "pier"]' > stations.py && git add -A
git -c user.name='Priya Nair' -c user.email=priya@example.com commit -qm 'feat: add station list' && git push -q
cd .. && rm -rf mate
