@echo off
setlocal enabledelayedexpansion

:: Get the full Windows path to the .bat file directory (trailing backslash removed)
set "WIN_PATH=%~dp0"
set "WIN_PATH=!WIN_PATH:~0,-1!"

:: Extract the drive letter and path (e.g., C and /Users/...)
set "DRIVE_LETTER=!WIN_PATH:~0,1!"
set "PATH_NO_DRIVE=!WIN_PATH:~2!"
set "PATH_NO_DRIVE=!PATH_NO_DRIVE:\=\/!"

:: Build the Git Bash path
set "BASH_PATH=/%DRIVE_LETTER%%PATH_NO_DRIVE%"

:: Name of your private key file
set "KEY_FILE=id_ed25519"

:: Debug print
echo Git Bash path: !BASH_PATH!/!KEY_FILE!

:: Run Git Bash and start the ssh-agent, add key, and keep terminal open
"C:\Program Files\Git\bin\bash.exe" -c "eval $(ssh-agent); ssh-add '!BASH_PATH!/!KEY_FILE!'; exec bash"

endlocal
