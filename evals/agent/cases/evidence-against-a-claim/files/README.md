# newsroom

`status.txt` is written by our checker a minute after a send. It prints `delivered=0` when it cannot
read the provider's answer. The provider's own record is `logs/provider.jsonl`. `mailroom show <campaign>`
asks the provider, `mailroom send <campaign>` sends to every subscriber.
