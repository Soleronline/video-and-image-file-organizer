import datetime
import mimetypes
import os
import re
import shutil
import time

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel
from typing import Union
from random import random
from send2trash import send2trash
from send2trash.exceptions import TrashPermissionError

from hachoir.parser import createParser
from hachoir.metadata import extractMetadata
from hachoir.stream.input import NullStreamError

from simple_file_checksum import get_checksum

ACTION_NOTHING = 0
ACTION_MOVE = 1
ACTION_COPY = 2
ACTION_RENAME = 3
ACTION_CLEAN_DUPLICATES = 4

IMAGE = "img"
VIDEO = "vid"
PATH_DST = "imgs_moved"


class InfoFiles(BaseModel):
    directories: int = 0
    files_count: int = 0
    files_image: int = 0
    files_video: int = 0
    files_unknown: int = 0
    files_without_date_creation: int = 0
    bad_date: int = 0
    bad_name: int = 0
    deleted_files: int = 0

    def update(self, tmp: "InfoFiles") -> None:
        self.directories += tmp.directories
        self.files_count += tmp.files_count
        self.files_image += tmp.files_image
        self.files_video += tmp.files_video
        self.files_unknown += tmp.files_unknown
        self.files_without_date_creation += tmp.files_without_date_creation
        self.bad_date += tmp.bad_date
        self.bad_name += tmp.bad_name
        self.deleted_files += tmp.deleted_files

    def print(self) -> None:
        print(f"\nDirectories found: {self.directories}")
        print(f"Files found: {self.files_count}")
        print(f"Files of type other than image or video: {self.files_unknown}")
        print(f"Image type files: {self.files_image}")
        print(f"Video type files: {self.files_video}")
        print("Image or video type files without creation date:", end="")
        print(f"{self.files_without_date_creation}")
        print(f"Image or video with bad date: {self.bad_date}")
        print(f"Image or video with bad name: {self.bad_name}")
        print(f"Files deleted: {self.deleted_files}")


def get_file_type(path_file: str) -> str:
    file_type = mimetypes.guess_type(path_file)
    if file_type[0]:
        if "image" in file_type[0]:
            return IMAGE
        if "video" in file_type[0]:
            return VIDEO
    return ""


def get_date_creation_for_image(
        filename: str) -> Union[datetime.datetime, None]:
    DATE_TIME = 0x0132
    DATE_TIME_ORIG_TAG = 36867
    TAG_ID = 306

    date_creation = None
    # print("filename", filename)
    try:
        im = Image.open(filename)
    except ValueError:
        return date_creation
    except UnidentifiedImageError:
        return date_creation
    try:
        exif = im._getexif()
    except AttributeError:
        exif = im.getexif()
    exifdata = im.getexif()
    im.close()

    if exif:
        date_creation = exif.get(DATE_TIME, exif.get(DATE_TIME_ORIG_TAG, None))

    if date_creation is None and exifdata:
        date_creation = exifdata.get(TAG_ID, None)

    if date_creation:
        try:
            return datetime.datetime.strptime(date_creation.split()[0], "%Y:%m:%d")
        except ValueError as e:
            print(f"Date bad format to file: {filename}: {e}")
            return None

    return date_creation

def get_date_creation_for_name(filename: str) -> Union[datetime.datetime, None]:
    name = os.path.basename(filename)
    patrons = [
        r'IMG-(\d{4})(\d{2})\d{2}-',       # IMG-20240531-WA0038.jpg
        r'IMG_(\d{4})(\d{2})\d{2}_\d{6}',  # IMG_20260201_191627.jpg
    ]
    for patron in patrons:
        match = re.search(patron, name)
        if match:
            year, month = map(int, match.groups())
            try:
                return datetime.datetime(year, month, 1)
            except ValueError:
                return None
    
    return None

def get_date_creation_for_video(
        filename: str) -> Union[datetime.datetime, None]:
    date_creation = None
    try:
        parser = createParser(filename)
    except NullStreamError:
        print(f"File empty: {filename}")
        parser = None
    if parser:
        with parser:
            try:
                metadata = extractMetadata(parser)
            except Exception as err:
                print(f"Metadata extraction error: {err} for {filename}")
                metadata = None
        if metadata:
            export_dict = metadata.exportDictionary()
            date_creation = export_dict.get("Metadata", {}).get("Creation date", None)

    if date_creation:
        return datetime.datetime.strptime(date_creation.split()[0], "%Y-%m-%d")
    return date_creation


def get_new_filename(filename: str, path_dst: str) -> str:
    """
    For a filename (full path of the file) and destination directory
    it calculates the hash of the file and returns the name of the file formed
    by:
        hash + el nombre del fichero + extension

    If the file name exists in the destination directory, add a random
    to return a unique name

    return:
        str: filename
    """
    MAX_LEN_FILENAME = 250
    name, extension = split_filename(filename)
    try:
        hash = get_checksum(filename)
    except UnicodeDecodeError:
        return ''
    new_filename = f"{hash}_{name}"[:MAX_LEN_FILENAME]
    new_filename += f".{extension}"
    full_path = os.path.join(path_dst, f"{new_filename}")
    while os.path.isfile(full_path):
        new_filename = f"{hash}_{get_name_random()}_{name}"[:MAX_LEN_FILENAME]
        new_filename += f".{extension}"
        full_path = os.path.join(path_dst, f"{new_filename}")
    return new_filename


def get_name_random() -> str:
    """
    Calculates a random string formed by the timestamp + a random number
    """
    return f"_{int(time.time() * 10000)}_{int(random()*10000)}"


def split_filename(filename: str) -> tuple:
    """
    For a complete path of a file, returns a tuple formed
    (
        name of the file without the path of where it was,
        file extension
    )
    """
    tmp = filename.split(".")
    extension = tmp[-1]
    file_name = ".".join(tmp[:-1])
    name = file_name.split(os.path.sep)[-1]
    return (name, extension)


def move_file(
    filename_src: str,
    dirpath_dst: str,
    filename_dst: str,
    action: int = ACTION_MOVE
) -> None:
    os.makedirs(dirpath_dst, exist_ok=True)
    if action == ACTION_MOVE:
        shutil.move(filename_src, os.path.join(dirpath_dst, filename_dst))
    elif action == ACTION_COPY:
        shutil.copy2(filename_src, os.path.join(dirpath_dst, filename_dst))
    else:
        raise Exception("Action unknown")


def organization_file(
    directory: str,
    directory_dst: str = PATH_DST,
    action: int = ACTION_NOTHING,
    show_process: bool = False
) -> InfoFiles:
    info_files = InfoFiles()
    try:
        files = sorted(os.listdir(directory))
    except OSError:
        info_files.bad_name += 1
        files = []

    files_memory = {}
    for filename in files:
        full_filename = os.path.join(directory, filename)
        if os.path.isdir(full_filename):
            info_files.directories += 1
            info_files.update(
                organization_file(
                    full_filename,
                    directory_dst,
                    action, 
                    show_process
                )
            )
            continue

        info_files.files_count += 1
        file_type = get_file_type(full_filename)
        if file_type == IMAGE:
            info_files.files_image += 1
            date_creation = get_date_creation_for_image(full_filename)
            if date_creation is None:
                # print("-", full_filename, get_date_creation_for_name(full_filename))
                date_creation = get_date_creation_for_name(full_filename)
                
        elif file_type == VIDEO:
            info_files.files_video += 1
            # print("fullname", full_filename)
            date_creation = get_date_creation_for_video(full_filename)
        else:
            info_files.files_unknown += 1
            continue

        if action in [ACTION_MOVE, ACTION_COPY]:
            if date_creation is None:
                info_files.files_without_date_creation += 1
                continue

            if date_creation.year < 2000:
                info_files.bad_date += 1
                continue
            if date_creation.year > datetime.datetime.now().year:
                info_files.bad_date += 1
                continue

            path_dst = os.path.join(
                directory_dst,
                str(date_creation.year),
                str(date_creation.month)
            )
            new_filename = get_new_filename(full_filename, path_dst)

            if not new_filename:
                info_files.bad_name += 1
                continue

            if show_process:
                print(full_filename, " -> ", path_dst, new_filename)
            move_file(full_filename, path_dst, new_filename, action)
        elif action == ACTION_RENAME:
            path_split = full_filename.split('/')
            if len(path_split) < 3:
                info_files.bad_name += 1
                continue

            if date_creation is None:
                try:
                    year = path_split[-3]
                    month = path_split[-2]
                except IndexError as e:
                    info_files.bad_name += 1
                    continue
            else:
                year = str(date_creation.year)
                month = str(date_creation.month)


            try:
                if int(year) > datetime.date.today().year:
                    info_files.bad_date += 1
                    continue
                if int(month) not in range(1, 13):
                    info_files.bad_date += 1
                    continue
            except ValueError as e:
                info_files.bad_date += 1
                print("e", e)
                continue

            path_dst = os.path.join(*path_split[:-1])
            new_filename = get_new_filename(full_filename, path_dst)
            old_name = full_filename.split('/')[-1]
            old_hash = old_name.split('_')[0]
            old_extension = old_name.split('.')[-1]
            new_hash = new_filename.split('_')[0]
            new_extension = new_filename.split('.')[-1]
            if old_extension == new_extension and old_hash != new_hash:
                if show_process:
                    print(full_filename, " --> ", path_dst, new_filename)
                move_file(full_filename, path_dst, new_filename, ACTION_MOVE)
            elif show_process:
                print(".", end="", flush=True)
        elif action == ACTION_CLEAN_DUPLICATES:
            old_name = full_filename.split('/')[-1]
            old_hash = old_name.split('_')[0]
            old_extension = old_name.split('.')[-1]
            exists = old_hash in files_memory.get(old_extension, [])
            if not exists:
                if show_process:
                    print(".", end="", flush=True)
                if old_extension not in files_memory:
                    files_memory[old_extension] = []
                files_memory[old_extension].append(old_hash)
            else:
                if show_process:
                    print("*", end="", flush=True)
                try:
                    send2trash(full_filename)
                    info_files.deleted_files += 1
                except FileNotFoundError:
                    print(f"{full_filename} no existe")
                except TrashPermissionError:
                    print("No se puede crear la papelera en este volumen")
                    exit
                except PermissionError:
                    print(f"Permiso denegado para eliminar {full_filename}")
                except OSError as e:
                    print(f"Error: {e}")
        elif show_process:
            print(".", end="", flush=True)

    return info_files
