import argparse
import sys
import platform
import time
import datetime
import zipfile
import hashlib
import json
import codecs
import uuid
import logging
import os
import io
import re
import html
import gzip
import shutil
import collections

def format_iso_date_string(text):
    return datetime.datetime.fromisoformat(text).strftime("%Y-%m-%d в %H:%M:%S")

def load_dictionary(dictionary, file_name, streamable=False):
    if streamable:
        with open(file_name, "r", encoding="utf-8") as dictionary_file:
            for line in dictionary_file:
                text = line.strip()
                if text:
                    data = json.loads(text)
                    if data:
                        key, value = data.popitem()
                        dictionary[key.lower()] = value
    else:
        with open(file_name, "r", encoding="utf-8") as dictionary_file:
            data = json.load(dictionary_file)
            dictionary.clear()
            dictionary.update({key.lower(): value for key, value in data.items()})

def append_dictionary(dictionary, key, value, file_name=None):
    if not(key is None or key == ""):
        dictionary[key.lower()] = value
        if file_name:
            with open(file_name, "a", encoding="utf-8") as dictionary_file:
                dictionary_file.write(json.dumps({key: value}, ensure_ascii=False) + "\n")

def gzip_file(file_name):
    with open(file_name, "rb") as source:
        with open(f"{file_name}.gz", "wb") as compressed:
            with gzip.GzipFile(fileobj=compressed, mode="wb", compresslevel=9, mtime=0) as target:
                shutil.copyfileobj(source, target)

def rotate_file(file_name, ext, depth=10):
    if os.path.exists(file_name):
        if not ext.startswith("."):
            ext = "." + ext

        last = f"{file_name}{ext}.{depth - 1}"
        if os.path.exists(last):
            os.remove(last)

        for i in range(depth - 1, 2, -1):
            old = f"{file_name}{ext}.{i - 1}"
            new = f"{file_name}{ext}.{i}"
            if os.path.exists(old):
                os.rename(old, new)

        current = f"{file_name}{ext}"
        if os.path.exists(current):
            os.rename(current, f"{current}.2")

        os.rename(file_name, current)

def app_data_dir(app_name):
    home_dir = os.path.expanduser("~")

    default_dir = ""
    base_dir = ""
    
    if sys.platform == "win32":
        # Windows
        default_dir = os.path.join(home_dir, "AppData", "Local")
        base_dir = os.getenv("LOCALAPPDATA") or default_win_dir
    elif sys.platform == "darwin":
        # macOS
        base_dir = os.path.join(home_dir, "Library", "Application Support")
    else:
        # POSIX
        default_dir = os.path.join(home_dir, ".local", "share")
        base_dir = os.getenv("XDG_DATA_HOME") or default_unix_dir

    return os.path.join(base_dir or default_dir or home_dir, app_name)

def set_logger(log):
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    logger.handlers = []
    formatter = logging.Formatter("%(asctime)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    file_formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(log, mode="a", encoding="utf-8")
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    console_formatter = logging.Formatter("%(message)s")
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)

    return logger

def format_bytes(size):
    prefix = "-" if size < 0 else ""
    measure = "байт"

    size = abs(float(size))
    
    if size >= 1024:
        units = ["К", "М", "Г", "Т"]
        unit_index = -1

        while size >= 1024 and unit_index < len(units) - 1:
            size /= 1024
            unit_index += 1

        return f"{prefix}{size:.2f} {units[unit_index]}{measure}"
    else:
        return f"{prefix}{size} {measure}"

def replace_ext(file_name, ext, count=1):
    if not ext.startswith("."):
        ext = "." + ext
    for i in range(count):
        file_name = os.path.splitext(file_name)[0]

    return os.path.splitext(file_name)[0] + ext

def smart_truncate(text, max_len=4096):
    end = "..."
    
    if len(text) <= max_len:
        return text

    limit = max_len - len(end)
    truncated = text[:limit]
    last_space = truncated.rfind(" ")
    if last_space != -1:
        truncated = truncated[:last_space]
    return truncated.rstrip(".,!?; ") + end

def file_key(file_name, size, timestamp):
    return f"{file_name}:{size}:{int(timestamp)}"

def create_index(author, title):
    # автор входит в индекс
    index = author

    # слова автора для фильтрации названия
    author_words = set(re.findall(r"\w+", author.lower()))

    # разбивка названия по пробелам
    title_words_orig = title.split()

    filtered_title = []
    for word in title_words_orig:
        # очищаем слово от знаков препинания для проверки
        clean_word = re.sub(r"[^\w]", "", word).lower()

        if clean_word not in author_words and clean_word != "":
            filtered_title.append(word)

    # cклеиваем автора и очищенный заголовок
    if filtered_title:
        index = index + " " + " ".join(filtered_title)

    return index

def get_book(file_name, format_ext):
    file_name = os.path.basename(file_name).lower()
    uid = os.path.splitext(file_name)[0]
    if uid.endswith(format_ext) and file_name.endswith((".zip", ".gz", ".bz2", ".xz", ".7z")):
        uid = os.path.splitext(uid)[0]
    return uid

def get_book_info(zip, file_name, block_size=16384):
    search_flags = re.DOTALL | re.IGNORECASE

    encoding = ""
    lang = ""
    author = ""
    title = ""
    genre = ""
    version = ""
    date = ""
    annotation = ""

    try:
        with zip.open(file_name) as book_file:
            # читаем начало файла
            data = book_file.read(block_size)

        # декодирование
        encoding_match = re.search(rb"encoding\s*=\s*[\"\'](.*?)[\"\']", data, re.IGNORECASE)
        if encoding_match:
            encoding = encoding_match.group(1).decode("ascii", errors="replace").strip()

        if encoding:
            codec = codecs.lookup(encoding).name
        else:
            codec = "utf-8"

        text = data.decode(codec, errors="replace")

        # ищем блок <lang>
        lang_match = re.search(r"<lang>(.*?)</lang>", text, search_flags)
        if lang_match:
            lang = html.unescape(re.sub(r"<.*?>", "", lang_match.group(1)).strip())

        # ищем блоки <author>
        author_blocks = re.findall(r"<author>(.*?)</author>", text, search_flags)
        for author_block in author_blocks:
            # извлекаем имя, фамилию и отчество (опционально)
            first_name = re.search(r"<first-name>(.*?)</first-name>", author_block, search_flags)
            last_name = re.search(r"<last-name>(.*?)</last-name>", author_block, search_flags)
            middle_name = re.search(r"<middle-name>(.*?)</middle-name>", author_block, search_flags)

            # очистка от тегов и лишних пробелов
            name_parts = []
            if first_name:
                name_parts.append(re.sub(r"<.*?>", "", first_name.group(1)).strip()[:256])
            if middle_name:
                name_parts.append(re.sub(r"<.*?>", "", middle_name.group(1)).strip()[:256])
            if last_name:
                name_parts.append(re.sub(r"<.*?>", "", last_name.group(1)).strip()[:256])
            # фильтруем пустые части и объединяем
            author = html.unescape(" ".join([p for p in name_parts if p]))

            if author:
                break

        # ищем блок <book-title>
        title_match = re.search(r"<book-title>(.*?)</book-title>", text, search_flags)
        if title_match:
            title = html.unescape(re.sub(r"<.*?>", "", title_match.group(1)).strip()[:256])
            title = " ".join(title.split()) if title else ""

        if not title:
            # ищем блок <title>
            title_match = re.search(r"<title>(.*?)</title>", text, search_flags)
            if title_match:
                title = html.unescape(re.sub(r"<.*?>", "", title_match.group(1)).strip()[:256])
                title = " ".join(title.split()) if title else ""

        # ищем блок <genre>
        genre_match = re.search(r"<genre>(.*?)</genre>", text, search_flags)
        if genre_match:
            genre = html.unescape(re.sub(r"<.*?>", "", genre_match.group(1)).strip()[:128])

        # ищем блок <version>
        version_match = re.search(r"<version>(.*?)</version>", text, search_flags)
        if version_match:
            version = html.unescape(re.sub(r"<.*?>", "", version_match.group(1)).strip()[:8])

        # ищем блок <date>
        date_match = re.search(r"<date>(.*?)</date>", text, search_flags)
        if date_match:
            date = html.unescape(re.sub(r"<.*?>", "", date_match.group(1)).strip()[:32])

        # ищем блок <annotation>
        annotation_match = re.search(r"<annotation>(.*?)</annotation>", text, search_flags)
        if annotation_match:
            annotation = html.unescape(re.sub(r"<.*?>", "", annotation_match.group(1)).strip()[:8192])
            annotation = smart_truncate(" ".join(annotation.split())) if annotation else ""
    except:
        pass

    return encoding, lang, author, title, genre, version, date, annotation

def main():
    start_time = datetime.datetime.now()

    system = " ".join((platform.system(), platform.release(), platform.machine()))

    parser = argparse.ArgumentParser(description="Сценарий сортировки архива библиотеки Librusec")
    parser.add_argument("-w", "--work-dir", help="Путь к рабочему каталогу")
    parser.add_argument("-r", "--archive-dir", help="Путь к каталогу с архивами")
    parser.add_argument("-a", "--authors-path", help="Путь к файлу авторов")
    parser.add_argument("-c", "--catalog-path", help="Путь к файлу каталога")
    parser.add_argument("-l", "--log", help="Файл протокола")
    parser.add_argument("-d", "--delete-before", help="Удалять отсутствующие книги")
    parser.add_argument("-e", "--clean-empty", action="store_true", help="Очищать от пустых каталогов")
    parser.add_argument("-i", "--ignore-history", action="store_true", help="Не загружать историю")
    parser.add_argument("-s", "--skip-existing", action="store_true", help="Пропускать обработанные книги")
    parser.add_argument("-u", "--store-unknown", action="store_true", help="Хранить книги без авторов")
    parser.add_argument("-m", "--store-metadata", action="store_true", help="Хранить данные о книгах")
    parser.add_argument("-p", "--repack", action="store_true", help="Переупаковывать уже сжатые")
    parser.add_argument("-t", "--test-mode", action="store_true", help="Не сохранять новые книги")
    parser.add_argument("-g", "--use-gzip", action="store_true", help="Использовать gzip для web")
    args = parser.parse_args()

    program_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    data_dir = app_data_dir("librusec")
    work_dir = args.work_dir or input("Введите путь к рабочему каталогу: ").strip().strip('"')
    archive_dir = args.archive_dir or input("Введите путь к каталогу с архивами: ").strip().strip('"')
    authors_path = args.authors_path or os.path.join(work_dir, "authors.json")
    catalog_path = args.catalog_path or os.path.join(work_dir, "catalog.json")
    history_path = os.path.join(data_dir, "history.json")
    genres_path = os.path.join(program_dir, "genres.json")
    exclusions_path = os.path.join(program_dir, "exclusions.txt")
    index_path = os.path.join(work_dir, "index.html")
    favicon_path = os.path.join(work_dir, "favicon.svg")
    log = args.log or os.path.join(data_dir, "process.log")
    delete_before = args.delete_before.lower()
    clean_empty = args.clean_empty
    ignore_history = args.ignore_history
    skip_existing = args.skip_existing
    store_unknown = args.store_unknown
    store_metadata = args.store_metadata
    repack = args.repack
    test_mode = args.test_mode
    use_gzip = args.use_gzip

    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)

    set_logger(log)

    terminal_width = 80

    logging.info(f"Запуск сценария сортировки архива библиотеки Librusec ({system})")
    logging.info("-"*terminal_width)
    for parser_action in parser._actions:
        if parser_action.dest != "help":
            parser_value = getattr(args, parser_action.dest)
            parser_description = parser_action.help
            if parser_action.dest == "authors_path": parser_value = authors_path
            if parser_action.dest == "catalog_path": parser_value = catalog_path
            if parser_action.dest == "log": parser_value = log
            if parser_description:
                logging.info(f"{parser_description:<32}: \"{parser_value}\"")
    logging.info("-"*terminal_width)

    if delete_before and delete_before not in ("rename", "purge"):
        logging.warning(f"Режим очистки \"{delete_before}\" не поддерживается")
        return

    if not os.path.exists(archive_dir):
        logging.error(f"Каталог \"{archive_dir}\" не найден")
        return

    # загружаем настройки
    settings = {}
    settings_file_path = os.path.join(program_dir, "settings.json")
    if os.path.exists(settings_file_path):
        try:
            with open(settings_file_path, "r", encoding="utf-8") as settings_file:
                settings = json.load(settings_file)
            logging.info(f"Получены настройки из файла \"{settings_file_path}\"")
        except Exception as e:
            logging.exception(f"Не удалось прочитать файл \"{settings_file_path}\": {e}")
            return
    else:
        logging.warning(f"Отсутствует файл настроек \"{settings_file_path}\", будут использованы значения по-умолчанию")

    settings["format"] = settings.get("format", "fb2").lower()
    settings["lang_list"] = settings.get("lang_list", "ru").lower()
    settings["compress"] = settings.get("compress", "zip:5")
    settings["save_history"] = settings.get("save_history", False)
    settings["books_subdir"] = settings.get("books_subdir", "books")
    settings["metadata_subdir"] = settings.get("metadata_subdir", "metadata")
    settings["author_ident"] = settings.get("author_ident", "guid")

    format_ext = settings["format"]
    format_ext = "." + format_ext if not format_ext.startswith(".") else format_ext

    archive_ext = ".zip"
    backup_ext = ".bak"

    author_ident = settings["author_ident"]
    if author_ident not in ("guid", "hash"):
        logging.error(f"Неизвестный тип UID: \"{author_ident}\"")
        return

    save_history = settings["save_history"]

    # допустимые языки
    langs = set()
    if settings["lang_list"]:
        try:
            for item in settings["lang_list"].split(","):
                lang = item.lower().strip()
                if lang:
                    langs.add(lang)
            if langs:
                langs_filter = ", ".join(sorted(langs))
                logging.info(f"Фильтр по языкам: {langs_filter}")
        except Exception as e:
            logging.exception(f"Не удалось установить фильтр по языкам: {e}")
            return

    # сжатие
    compress = settings["compress"].split(":")
    compresstype = compress[0].strip()
    compresslevel = None
    
    if compresstype == "":
        pass
    elif compresstype in ("zip", "gzip", "gz", "bzip2", "bz2", "lzma", "xz"):
        try:
            compresslevel = int(compress[1].strip()) if len(compress) > 1 else 5
        except Exception as e:
            logging.exception(f"Не удалось установить степень сжатия: {e}")
            return
    elif compresstype in ("7zip", "7z"):
        try:
            import py7zr
        except ImportError:
            logging.error(f"Библиотека поддержки формата \"{compresstype}\" не установлена (pip install py7zr)")
            return
    else:
        logging.error(f"Тип сжатия \"{compresstype}\" не поддерживается")
        return

    if compresstype:
        if compresstype == "gzip": compresstype = "gz"
        if compresstype == "bzip2": compresstype = "bz2"
        if compresstype == "lzma": compresstype = "xz"
        if compresstype == "7zip": compresstype = "7z"

        if compresslevel is not None:
            logging.info(f"Установлено сжатие \"{compresstype}\", уровень {compresslevel}")
        else:
            logging.info(f"Установлено сжатие \"{compresstype}\"")
    else:
        logging.warning("Сжатие не установлено")

    # жанры
    genres = {}
    if os.path.exists(genres_path):
        try:
            load_dictionary(genres, genres_path)
            logging.info(f"Загружены жанры из файла \"{genres_path}\" ({len(genres)})")
        except Exception as e:
            logging.exception(f"Не удалось прочитать файл жанров \"{genres_path}\": {e}")
            return
    else:
        logging.warning(f"Отсутствует файл жанров \"{genres_path}\"")

    # загружаем историю обработанных архивов
    history = {}
    if os.path.exists(history_path):
        try:
            load_dictionary(history, history_path, True)
            logging.info(f"Обработанных ранее архивов: {len(history)}")
        except Exception as e:
            logging.exception(f"Не удалось прочитать файл истории \"{history_path}\": {e}")
            return

    # загружаем словарь авторов
    authors = {}
    if os.path.exists(authors_path):
        try:
            load_dictionary(authors, authors_path, True)
            logging.info(f"Имеющихся авторов: {len(authors)}")
        except Exception as e:
            logging.exception(f"Не удалось прочитать словарь авторов \"{authors_path}\": {e}")
            return

    # загружаем каталог книг
    books = {}
    book_file_names = set()
    if os.path.exists(catalog_path):
        try:
            with open(catalog_path, "r", encoding="utf-8") as catalog:
                for line in catalog:
                    data = json.loads(line)
                    for file_name in data:
                        if file_name:
                            books[get_book(file_name, format_ext)] = data[file_name][0]
                            book_file_names.add(file_name.lower())
            logging.info(f"Имеющихся книг: {len(books)} ({len(book_file_names)} файлов)")
        except Exception as e:
            logging.error(f"Не удалось прочитать каталог книг \"{catalog_path}\": {e}")
            return

    # исключения
    if os.path.exists(exclusions_path):
        try:
            with open(exclusions_path, "r") as exclusions_file:
                exclusions = {line.strip() for line in exclusions_file if line.strip()}
            logging.info(f"Исключенных книг: {len(exclusions)}")
        except Exception as e:
            logging.exception(f"Не удалось прочитать файл исключений \"{exclusions_path}\": {e}")
            return

    # получение перечня архивов
    zip_list = []
    logging.info(f"Поиск архивов (\"*{archive_ext}\") в \"{archive_dir}\"...")
    for root, dirs, files in os.walk(archive_dir):
        for current_file in files:
            if current_file.lower().endswith(archive_ext):
                zip_list.append(os.path.join(root, current_file))
    if zip_list:
        logging.info(f"Обнаружено архивов: {len(zip_list)}")
    else:
        logging.warning(f"В каталоге \"{archive_dir}\" и его подкаталогах нет архивов")

    # очистка
    if zip_list and delete_before and os.path.exists(catalog_path):
        logging.info(f"Сравнение содержимого \"{catalog_path}\" и \"{archive_dir}\"...")

        # получение остатка книг, которых нет в источнике
        obsolete_books = set(books)
        for zip_file_path in zip_list:
            with zipfile.ZipFile(zip_file_path, "r") as zip:
                for file_name in (name for name in zip.namelist() if name.lower().endswith((format_ext, archive_ext))):
                    obsolete_books.discard(get_book(file_name, format_ext))

        if obsolete_books:
            logging.info(f"Обнаружено {len(obsolete_books)} книг, отсутствующих в \"{archive_dir}\"")

            yn = "[y/N]: "
            answer = "y"
            match delete_before:
                case "rename":
                    answer = input(f"Файлы лишних книг будут переименованы в \"*.bak\", продолжить? {yn}").lower().strip()
                case "purge":
                    answer = input(f"Файлы лишних книг будут удалены безвозвратно, продолжить? {yn}").lower().strip()

            if answer == "y":
                rotate_file(catalog_path, backup_ext)
                backup_catalog_path = catalog_path + backup_ext
                logging.info(f"Создана резервная копия каталога: {backup_catalog_path}")

                obsolete_book_file_count = 0
                obsolete_metadata_file_count = 0
                try:
                    with open(backup_catalog_path, "r", encoding="utf-8") as catalog:
                        for line in catalog:
                            data = json.loads(line)
                            for file_name in data:
                                book = get_book(file_name, format_ext)
                                if book in obsolete_books:
                                    try:
                                        subdir = data[file_name][0]

                                        # книги
                                        file_kind = "файл книги"
                                        book_path = os.path.join(work_dir, settings["books_subdir"], subdir, file_name)
                                        if os.path.exists(book_path):
                                            match delete_before:
                                                case "rename":
                                                    rotate_file(book_path, backup_ext)
                                                    logging.info(f"Переименован {file_kind}: \"{book_path}\" -> \"{os.path.basename(book_path) + backup_ext}\"")
                                                case "purge":
                                                    os.remove(book_path)
                                                    logging.info(f"Удален {file_kind}: \"{book_path}\"")
                                        obsolete_book_file_count += 1

                                        # метаданные
                                        file_kind = "файл метаданных"
                                        if file_name.endswith((format_ext + ".gz", format_ext + ".bz2", format_ext + ".xz")):
                                            ext_count = 2
                                        else:
                                            ext_count = 1
                                        metadata_path = os.path.join(work_dir, settings["metadata_subdir"], subdir, replace_ext(file_name, ".json", ext_count))
                                        if os.path.exists(metadata_path):
                                            match delete_before:
                                                case "rename":
                                                    rotate_file(metadata_path, backup_ext)
                                                    logging.info(f"Переименован {file_kind}: \"{metadata_path}\" -> \"{os.path.basename(metadata_path) + backup_ext}\"")
                                                case "purge":
                                                    os.remove(metadata_path)
                                                    logging.info(f"Удален {file_kind}: \"{metadata_path}\"")
                                        obsolete_metadata_file_count += 1

                                        del books[book]
                                        book_file_names.discard(file_name)
                                    except Exception as e:
                                        with open(catalog_path, "a", encoding="utf-8") as catalog:
                                            catalog.write(line)
                                        logging.error(f"Не удалось выполнить удаление книги \"{book}\": {e}")
                                else:
                                    with open(catalog_path, "a", encoding="utf-8") as catalog:
                                        catalog.write(line)

                    logging.info(f"Очищено файлов книг: {obsolete_book_file_count}")
                    logging.info(f"Очищено файлов метаданных: {obsolete_metadata_file_count}")
                    logging.info(f"Осталось книг: {len(books)} ({len(book_file_names)} файлов)")
                except Exception as e:
                    logging.exception(f"Не удалось прочитать каталог книг \"{catalog_path}\": {e}")
                    return
            else:
                logging.info(f"Введено \"{answer}\", удаление не будет выполнено")
        else:
            logging.info(f"Отсутствующих книг в \"{archive_dir}\" не обнаружено")

    # очистка от пустых папок
    if clean_empty:
        logging.info(f"Очистка от пустых папок в \"{work_dir}\"...")
        empty_dir_count = 0
        for root, dirs, files in os.walk(work_dir, topdown=False):
            for dir in dirs:
                dir_path = os.path.join(root, dir)
                if not os.listdir(dir_path):
                    try:
                        os.rmdir(dir_path)
                        empty_dir_count += 1
                        logging.info(f"Удалена пустая папка: \"{dir_path}\"")
                    except Exception as e:
                        logging.exception(f"Ошибка при удалении пустой папки \"{dir_path}\": {e}")
        if empty_dir_count:
            logging.info(f"Всего удалено пустых папок в \"{work_dir}\": {empty_dir_count}")
        else:
            logging.info(f"Пустых папок в \"{work_dir}\" не найдено")

    used_langs = collections.Counter()
    skipped_langs = collections.Counter()
    no_langs = 0

    archive_count = 0
    all_file_count = 0
    all_new_file_count = 0

    # перебор найденных архивов
    for zip_file_path in zip_list:
        archive_count += 1
        zip_file_name = os.path.basename(zip_file_path)

        stats = os.stat(zip_file_path)
        key = file_key(zip_file_name, stats.st_size, stats.st_mtime)

        # обработанные ранее архивы пропускаем
        if key in history and not ignore_history:
            logging.info(f"Архив \"{zip_file_name}\" уже был обработан {format_iso_date_string(history[key])}")
            continue

        logging.info(f">>> Обработка архива \"{zip_file_name}\"...")

        try:
            file_count = 0
            new_file_count = 0

            with zipfile.ZipFile(zip_file_path, "r") as zip:
                file_list = zip.namelist()
                archive_capacity = len(file_list)
                logging.info(f"Количество файлов в архиве: {archive_capacity}")

                single_file_archive = archive_capacity == 1

                for file_name in file_list:
                    if not file_name.lower().endswith((format_ext, archive_ext)):
                        continue

                    file_count += 1

                    current_zip = zip
                    current_file_name = file_name

                    nested_key = ""
                    nested_zip = None
                    buffer = None

                    # если это вложенный архив с одним файлом
                    if file_name.lower().endswith(archive_ext):
                        nested_zip_file_name = os.path.basename(file_name)

                        info = zip.getinfo(file_name)
                        nested_key = file_key(nested_zip_file_name, info.file_size, time.mktime(info.date_time + (0, 0, -1)))

                        if nested_key in history and not ignore_history:
                            logging.info(f"Вложенный архив \"{nested_zip_file_name}\" уже был обработан {format_iso_date_string(history[nested_key])}")
                            continue                        

                        buffer = io.BytesIO(zip.read(file_name))
                        try:
                            # чтение вложенного архива
                            nested_zip = zipfile.ZipFile(buffer)
                            nested_file_list = nested_zip.namelist()
                            nested_file_count = len(nested_file_list)
                            if nested_file_count > 0:
                                nested_file_name = nested_file_list[0]
                            else:
                                nested_file_name = None
                        except Exception as e:
                            logging.exception(f"Не удалось прочитать вложенный архив \"{file_name}\": {e}")
                            buffer.close()
                            continue

                        if (
                            # если в нем единственный файл с нужным расширением
                            nested_file_count == 1
                            # и это файл с нужным расширением
                            and nested_file_name.endswith(format_ext)
                            # и имя архива равно имени вложенного файла
                            and os.path.splitext(os.path.basename(nested_file_name))[0].lower() == os.path.splitext(os.path.basename(file_name))[0].lower()
                        ):
                            current_zip = nested_zip
                            current_file_name = nested_file_name
                            single_file_archive = True
                        else:
                            nested_zip.close()
                            buffer.close()
                            continue

                    try:
                        file_state = "новый файл"

                        # uid книги
                        book = get_book(current_file_name, format_ext)

                        # определяем, надо ли в этот раз обрабатывать файл
                        if book in exclusions:
                            logging.info(f"{file_count}: \"{current_file_name}\" (исключен)")
                            continue
                        if book in books and skip_existing:
                            logging.info(f"{file_count}: \"{current_file_name}\" (обработан ранее)")
                            continue

                        # попытка определить данные о книге
                        encoding, lang, author, title, genre, version, date, annotation = get_book_info(current_zip, current_file_name)

                        author_uid = "0"
                        save_author = False

                        # если книга есть в каталоге, uid автора нужно брать у нее, чтобы не изменился
                        if book in books:
                            author_uid = books[book]

                            # если автора нет в базе, надо добавить
                            if author and author.lower() not in authors:
                                if author_uid:
                                    append_dictionary(authors, author, author_uid, authors_path)
                                else:
                                    logging.error(f"Не удалось получить UID автора для книги \"{book}\"")
                                    return
                        # определяем uid автора
                        elif author:
                            # если новый автор
                            if author.lower() not in authors:
                                # вычислить новый uid
                                match author_ident:
                                    case "guid":
                                        author_uid = uuid.uuid4().hex
                                    case "hash":
                                        author_uid = hashlib.md5(author.lower().encode("utf-8")).hexdigest()

                                # добавить в базу
                                if author_uid:
                                    append_dictionary(authors, author, author_uid, authors_path)
                                else:
                                    logging.error(f"Не удалось вычислить UID для автора \"{author}\"")
                                    return
                            else:
                                author_uid = authors[author.lower()]

                        # наименование автора не должно быть пустым
                        if not author:
                            author = "Неизвестен"

                        # нормализация языка
                        if lang:
                            lang = lang.lower()

                        # наименование жанра
                        if genre:
                            genre_title = genres.get(genre.lower())
                            if genre_title:
                                genre = genre_title
                            else:
                                logging.warning(f"Неизвестный жанр: \"{genre}\"")

                        # файл книги
                        book_file_name = os.path.basename(current_file_name).lower()
                        if compresstype in ("zip", "7z"):
                            book_file_name = replace_ext(book_file_name, compresstype)
                        elif compresstype:
                            book_file_name = book_file_name + replace_ext("", compresstype)
                        else:
                            pass
                        book_path = os.path.join(work_dir, settings["books_subdir"], author_uid, book_file_name)

                        # файл метаданных
                        metadata_file_name =  replace_ext(os.path.basename(current_file_name).lower(), ".json")
                        metadata_path = os.path.join(work_dir, settings["metadata_subdir"], author_uid, metadata_file_name)

                        if author_uid != "0" or store_unknown:
                            if lang in langs or not lang or not langs:
                                if lang:
                                    used_langs[lang] += 1
                                else:
                                    no_langs += 1
                                # копирование/переупаковка файла
                                if not test_mode and not os.path.exists(book_path):
                                    new_file_count += 1
                                    os.makedirs(os.path.dirname(book_path), exist_ok=True)

                                    # если в архиве только один файл, и нужен zip, то вместо повторного сжатия - копируем как есть
                                    if single_file_archive and compresstype == "zip" and not repack:
                                        if not nested_zip:
                                            shutil.copyfile(zip_file_path, book_path)
                                        else:
                                            buffer.seek(0)
                                            with open(book_path, "wb") as book_file:
                                                book_file.write(buffer.getbuffer())
                                        file_state = "готовый ZIP"
                                    else:
                                        with current_zip.open(current_file_name) as archived_data:
                                            data = archived_data.read()
                                            match compresstype:
                                                case "":
                                                    with open(book_path, "wb") as target:
                                                        target.write(data)
                                                case "zip":
                                                    with zipfile.ZipFile(book_path, "w", zipfile.ZIP_DEFLATED, compresslevel=compresslevel) as target:
                                                        target.writestr(os.path.basename(current_file_name), data)
                                                case "gzip":
                                                    with gzip.open(book_path, "wb", compresslevel=compresslevel) as target:
                                                        target.write(data)
                                                case "bzip2":
                                                    with bz2.open(book_path, "wb", compresslevel=compresslevel) as target:
                                                        target.write(data)
                                                case "lzma":
                                                    with lzma.open(book_path, "wb", preset=compresslevel) as target:
                                                        target.write(data)
                                                case "7z":
                                                    with py7zr.SevenZipFile(book_path, "w") as target:
                                                        target.writestr(data, os.path.basename(current_file_name))
                                else:
                                    file_state = "уже есть"

                                # сохраняем данные о книге
                                if not test_mode and store_metadata and not os.path.exists(metadata_path):
                                    os.makedirs(os.path.dirname(metadata_path), exist_ok=True)
                                    with open(metadata_path, "w", encoding="utf-8") as metadata_file:
                                        json.dump(
                                            {
                                                "encoding": encoding,
                                                "lang": lang,
                                                "author": author,
                                                "title": title,
                                                "genre": genre,
                                                "version": version,
                                                "date": date,
                                                "annotation": annotation
                                            },
                                            metadata_file,
                                            ensure_ascii=False,
                                            indent=0
                                        )

                                # добавляем книгу в каталог
                                if book_file_name not in book_file_names and os.path.exists(book_path):
                                    book_file_names.add(book_file_name)
                                    with open(catalog_path, "a", encoding="utf-8") as catalog:
                                        catalog.write(
                                            json.dumps(
                                                {book_file_name: [author_uid, create_index(author, title), os.path.getsize(book_path)]},
                                                ensure_ascii=False
                                            )
                                            +
                                            "\n"
                                        )
                                books[book] = author_uid
                            else:
                                if lang:
                                    skipped_langs[lang] += 1
                                file_state = "пропущен: язык не из списка"
                        else:
                            file_state = "пропущен: не указан автор"

                        logging.info(f"{file_count}: <{lang or 'N/A'}> {author_uid} [{author}] <- \"{book_file_name}\" ({file_state}) <- \"{file_name}\"")
                    finally:
                        if nested_zip:
                            nested_zip.close()
                        if buffer:
                            buffer.close()

                    if save_history:
                        append_dictionary(history, nested_key, datetime.datetime.now().isoformat(), history_path)

            # сохраняем состояние после каждого успешного архива
            if save_history:
                append_dictionary(history, key, datetime.datetime.now().isoformat(), history_path)

            logging.info(f"Готово (всего файлов: {file_count}, из них новых: {new_file_count})")

            all_file_count += file_count
            all_new_file_count += new_file_count
        except Exception as e:
            logging.exception(f"Не удалось обработать архив: {e}")

    logging.info(f"Обработано архивов: {archive_count} (всего файлов: {all_file_count}, из них новых: {all_new_file_count})")

    if used_langs:
        used_langs_agg = ", ".join([f"{lang} ({used_langs[lang]})" for lang in sorted(used_langs)])
        logging.info(f"Использованные языки: {used_langs_agg}")
    if skipped_langs:
        skipped_langs_agg = ", ".join([f"{lang} ({skipped_langs[lang]})" for lang in sorted(skipped_langs)])
        logging.info(f"Пропущенные языки: {skipped_langs_agg}")
    if no_langs:
        logging.info(f"Без языка: {no_langs}")

    # web-оглавление
    try:
        shutil.copyfile(os.path.join(program_dir, "index.html"), index_path)
        logging.info(f"Скопирован файл: \"{index_path}\"...")
    except Exception as e:
        logging.exception(f"Не удалось скопировать \"index.html\": {e}")

    # web-иконка
    try:
        shutil.copyfile(os.path.join(program_dir, "favicon.svg"), favicon_path)
        logging.info(f"Скопирован файл: \"{favicon_path}\"...")
    except Exception as e:
        logging.exception(f"Не удалось скопировать \"favicon.svg\": {e}")

    # сжатие файлов для web
    if use_gzip:
        for path in [index_path, authors_path, catalog_path]:
            if os.path.exists(path):
                logging.info(f"Сжатие файла \"{path}\"...")

                gzip_file(path)

                size = os.stat(path).st_size
                comp_size = os.stat(path + ".gz").st_size
                logging.info(f"Готово ({format_bytes(comp_size - size)}, {(size / comp_size):.2f}:1)")

    end_time = datetime.datetime.now()
    logging.info(f"Время выполнения: {end_time - start_time}")

if __name__ == "__main__":
    main()
