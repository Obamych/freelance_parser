from typing import Literal

SourceId = Literal["kwork", "freelance", "flru"]
SourceFilter = Literal["", "kwork", "freelance", "flru"]
NotificationSource = Literal["all", "kwork", "freelance", "flru"]

SOURCES = {
    "kwork": ("https://kwork.ru/", "Kwork"),
    "freelance": ("https://freelance.ru/", "Freelance.ru"),
    "flru": ("https://www.fl.ru/", "FL.ru"),
}
