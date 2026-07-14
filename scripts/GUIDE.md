# Executions

### 20 invocaciones, 0.5s de espera entre cada una
`python scripts/load_test.py -n 20`                          

### # misma sesión para las 50
python scripts/load_test.py -n 50 --delay 2 --session shared

### # prompts propios + ver respuestas
python scripts/load_test.py -n 10 --prompts-file mis_prompts.txt -v