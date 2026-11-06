from abc import ABC, abstractmethod


class BusinessSearchProvider(ABC):
    @abstractmethod
    def search(self, keyword, country, state="", county="", city="", zip_code="", limit=20):
        raise NotImplementedError
