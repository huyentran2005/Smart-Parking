Import("env")

if env.IsIntegrationDump():
    Return()

environment = env.subst("$PIOENV")
python = env.subst("$PYTHONEXE")

env.AddCustomTarget(
    "upload-all",
    None,
    [
        f'"{python}" -m platformio run --environment {environment} --target upload',
        f'"{python}" -m platformio run --environment {environment} --target uploadfs',
    ],
    title="Upload all",
    description="Uploads the ESP32 firmware and then the LittleFS audio files.",
)
