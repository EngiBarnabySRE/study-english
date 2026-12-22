# Запись фраз

Скрипты делают MP3 для слов, примеров, фраз курса, диалогов и рассказов. Голоса синтезирует [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), лицензия Apache 2.0. Проверяет записи распознаватель [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), лицензия CC BY 4.0. Всё работает на своём компьютере, тексты никуда не отправляются. Готовые файлы в Git не хранятся.

## Что понадобится

- Python 3.12, ffmpeg и около 1,5 ГБ места.
- Файлы `kokoro-v1.0.onnx` и `voices-v1.0.bin` из [релизов kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx/releases).
- Папка `sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8` из [релизов sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models).
- Колода `data/seed.apkg` и файлы `service/*.json.gz`, как для обычного запуска.

```sh
python3.12 -m venv voice-env
voice-env/bin/pip install kokoro-onnx "misaki[en]" sherpa-onnx soundfile
```

## Порядок

Список фраз собирается в основном окружении проекта, остальное в отдельном. Каждую команду можно прервать и запустить снова, готовые файлы останутся.

```sh
python tools/voice/texts.py texts.json
voice-env/bin/python tools/voice/make.py texts.json audio --models models
voice-env/bin/python tools/voice/check.py texts.json audio --recogniser parakeet --models models
voice-env/bin/python tools/voice/check.py texts.json audio --recogniser parakeet --models models --fix
voice-env/bin/python tools/voice/check.py texts.json audio --index
```

На четырёх ядрах запись занимает несколько часов. Чтобы занять все ядра, запустите `make.py` и `check.py` несколько раз одновременно с `--part 1/4`, `--part 2/4` и так далее.

- `texts.py` перечисляет всё, что приложение может произнести. Одна и та же фраза записывается один раз.
- `pronounce.py` хранит произношение. Если слово звучит неверно, добавьте его в LEXICON, HEADWORDS или HOMOGRAPHS, удалите файл и запустите `make.py` снова.
- `check.py` сравнивает услышанное с текстом по звукам. Отдельное слово он слушает четыре раза: само по себе и в конце трёх коротких фраз. Сомнительные записи он делает заново другими голосами, оставляет самую понятную и выводит то, что осталось проверить на слух. Сомнительным считается слово, которое не поняли хотя бы два раза из четырёх. С `--doubt 0` он пробует улучшить каждое слово, которое поняли не все четыре раза. С `--index` он пишет `index.json`, без которого приложение не увидит записи.

Имя файла вычисляется из текста фразы. Если изменить текст в приложении, для новой фразы понадобится новая запись, а старую можно удалить.

## Перенос на сервер

Скопируйте папку `audio` в `/opt/study-english/audio` и дайте пользователю studyenglish право на чтение. Затем перезапустите службу.
