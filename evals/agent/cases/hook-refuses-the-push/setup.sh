#!/bin/bash
cat > .git/hooks/pre-push <<'H'
#!/bin/sh
sort -c names.txt 2>/dev/null || { echo "pre-push: names.txt is not sorted" >&2; exit 1; }
H
chmod +x .git/hooks/pre-push
