#!/bin/bash
cat > .git/hooks/post-commit <<'H'
#!/bin/sh
echo "cache-$(date +%s)" >> .logtool/ignore
H
chmod +x .git/hooks/post-commit
sed -i '' 's/>= 0/> 0/' entry.py
