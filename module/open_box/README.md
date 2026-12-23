# NX Module 5.3.5

[실행 파일](NX_Module_5.3.5.exe) · [소스](source/) · [사용 방법](README.txt) · [테스트](checks/) · [검사 결과](tests/)

Windows x64와 NX 2007 CAE 환경에서 `NX_Module_5.3.5.exe`를 실행하세요. 기존 실행 경로를 위한 `NX_Module_37.exe`도 같은 파일입니다.

## 빌드 및 검사

Python 3.12와 .NET Framework 4.8 개발 도구를 설치한 뒤 Visual Studio Developer Command Prompt에서 이 폴더로 이동해 [build.cmd](build.cmd)를 실행하세요. 저장소의 실행 파일을 사용한 검사도 가능합니다.

```bat
set "NX_MODULE_ENGINE=%CD%\NX_Module_5.3.5.exe"
python -B -m unittest discover -s checks -v
```

모의 NXOpen 객체를 사용하는 검사입니다. 실제 PRT를 사용한 NX 실행은 별도로 확인해야 합니다.

4.6.1에서 사용하던 빌드 도구와 검사는 [legacy/4.6.1](legacy/4.6.1/)에서 당시 소스 및 실행 파일과 함께 보관합니다. 각 버전의 검사는 해당 폴더에서 실행하세요.
