import aiohttp


class ManagerError(Exception):
    """Worth showing to the person who asked."""


class PlayersOnline(ManagerError):
    pass


class Manager:
    """Asks the manager service to do things. Starting a modded world can take many minutes."""

    def __init__(self, url: str, token: str):
        self.url, self.token = url.rstrip("/"), token
        self._session: aiohttp.ClientSession | None = None

    async def call(self, method: str, **arguments):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=aiohttp.ClientTimeout(total=3 * 3600, connect=10))
        try:
            async with self._session.post(f"{self.url}/{method}", json=arguments) as response:
                body = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise ManagerError("The server manager isn't answering.") from error
        if response.status == 409:
            raise PlayersOnline(body["error"])
        if response.status != 200:
            raise ManagerError(body.get("error", "Something went wrong."))
        return body["result"]

    async def close(self) -> None:
        if self._session:
            await self._session.close()
