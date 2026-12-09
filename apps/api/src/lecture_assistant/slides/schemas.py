from datetime import datetime

from pydantic import BaseModel


class SlidesOut(BaseModel):
    page_count: int
    # Pages with readable text; scanned images have none and help the AI less.
    pages_with_text: int
    size_bytes: int
    uploaded_at: datetime
