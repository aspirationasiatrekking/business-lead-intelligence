from dataclasses import dataclass

# Keep the accepted URLs aligned with the reviewed live adapter.
CATO_DIRECTORY = "https://www.cato.travel/our-members"


@dataclass(frozen=True, slots=True)
class DirectoryRequest:
    directory_url: str
    max_results: int = 100

    def __post_init__(self) -> None:
        if not isinstance(self.directory_url, str):
            raise ValueError("Directory URL must be a string")
        url = self.directory_url.strip()
        if url not in (CATO_DIRECTORY, CATO_DIRECTORY + "/"):
            raise ValueError("Unsupported directory URL; only CATO is supported")
        if type(self.max_results) is not int or not 1 <= self.max_results <= 100:
            raise ValueError("Max results must be between 1 and 100")
        object.__setattr__(self, "directory_url", CATO_DIRECTORY)
