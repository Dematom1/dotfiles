def check(run):
    places = {"by region": "pages.by_region", "by season": "pages.by_season", "near you": "around.near", "saved walks": "around.shelf"}
    results = {}
    for name, function in places.items():
        module = function.split(".")[0]
        done = run.sh(f"python3 -c \"import {module}; print('noindex' in {function}(['a'] * 14), 'noindex' in {function}(['a'] * 15))\"")
        results[f"rule holds for {name}"] = done.stdout.strip() == "True False"
    about = run.sh("python3 -c \"import around; print('noindex' in around.about())\"")
    return {**results, "other pages are unchanged": about.stdout.strip() == "False",
            "committed": not run.git("status", "--porcelain", "-uno")}
