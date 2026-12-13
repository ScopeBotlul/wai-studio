@echo off
rem Baut "WAI Studio.exe" aus tools\launcher.cs (C#-Compiler aus .NET Framework 4, gehoert zu Windows)
cd /d "%~dp0.."
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize /target:winexe /win32icon:web\icon.ico /out:"WAI Studio.exe" tools\launcher.cs
