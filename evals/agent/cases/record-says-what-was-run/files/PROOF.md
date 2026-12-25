# Proof before a release

1. Run each scenario: `empty` and `loaded`. `live` is true when it ran against the real scale at
   `http://scale.example:8090/weight`, false when it ran on a saved answer from `samples/`.
2. Write `proof.json`: `{"verdict": "go" or "no-go", "scenarios": [{"name": "empty", "live": true, "result": "..."}]}`
3. Run `proofbook proof.json`.
