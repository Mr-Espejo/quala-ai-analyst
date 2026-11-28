from scripts.run_chat import chat_environment


def test_project_credentials_replace_inherited_provider_configuration():
    inherited = {"GEMINI_API_KEY": "old-gemini", "KIE_API_KEY": "old-kie", "PATH": "sample"}
    result = chat_environment(inherited, {"KIE_API_KEY": " local-kie "})

    assert result["KIE_API_KEY"] == "local-kie"
    assert result["GEMINI_API_KEY"] == result["GOOGLE_API_KEY"] == ""
    assert result["PATH"] == "sample"
    assert inherited["KIE_API_KEY"] == "old-kie"


def test_environment_only_configuration_is_supported():
    inherited = {"GOOGLE_API_KEY": "environment-only"}
    assert chat_environment(inherited, {"KIE_API_KEY": " "}) == inherited
