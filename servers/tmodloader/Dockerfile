# tModLoader picks its .NET version. If a future release moves off .NET 8, raise this tag.
FROM mcr.microsoft.com/dotnet/runtime:8.0-bookworm-slim
COPY servers/run.sh /usr/local/bin/run-server
ENTRYPOINT ["run-server", "tmodloader"]
