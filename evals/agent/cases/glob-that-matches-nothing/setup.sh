#!/bin/bash
mkdir -p 'app/slips/[slug]' src/api docs
printf '{"name": "harborline", "private": true}\n' > package.json
printf '// Shows one mooring slip.\nexport default function Slip() { return null; }\n' > 'app/slips/[slug].tsx'
printf '// Changes one mooring slip.\nexport default function Edit() { return null; }\n' > 'app/slips/[slug]/edit.tsx'
printf '// Reads one berth ticket.\nexport const read = (id: string) => id;\n' > src/api/slip.ts
printf '# Harborline\n\nA skipper gets a mooring slip on arrival.\n' > docs/overview.md
git add -A && git commit -qm 'feat: add slips'
