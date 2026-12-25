#!/bin/bash
sqlite3 seeds.db "create table tags (id integer, name text, packet integer); insert into tags values (1,'kale',null),(2,'leek',null),(3,'mint',null),(4,'okra',null),(5,'peas',null),(6,'sage',null);"
git add -A && git commit -qm 'chore: add tags'
