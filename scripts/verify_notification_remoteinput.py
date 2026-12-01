"""Owned emulator only: real RemoteInput delivery into a synthetic fixture app.

The fixture uses a supported package ID to exercise native checks, has no
network permission and is never the real Zalo app. Existing installations are
never replaced. It is not part of Aura's production APK or Gradle project.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
SDK=Path(os.environ['LOCALAPPDATA'])/'Android/Sdk'
SERIAL='emulator-5580'
AVD='aura-masterplan-smoke-20261102'


def require_owned_emulator(call,adb,serial,avd):
    identity=call([adb,'-s',serial,'emu','avd','name']).splitlines()
    if not identity or identity[0].strip()!=avd:
        raise RuntimeError('Emulator identity changed; refusing any further device mutation or cleanup')


def main():
    assert os.name=='nt' and SERIAL.startswith('emulator-')
    adb=str(SDK/'platform-tools/adb.exe')
    artifact=ROOT/'artifacts/notification_remoteinput_native.log'
    report={'synthetic_fixture':True,'real_messaging_app':False,'external_message_sent':False,'serial':SERIAL,'passed':False}
    process=None;installed=False;owns_device=False;started=time.monotonic()
    flags={'creationflags':subprocess.CREATE_NO_WINDOW}
    def call(argv,*,cwd=ROOT,timeout=180):
        result=subprocess.run(argv,cwd=cwd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,**flags)
        with artifact.open('a',encoding='utf-8') as stream:stream.write(result.stdout+result.stderr+'\n')
        if result.returncode:raise RuntimeError('Verification command failed; inspect the native log')
        return result.stdout
    def device(*args,timeout=60):
        if owns_device:require_owned_emulator(call,adb,SERIAL,AVD)
        return call([adb,'-s',SERIAL,*args],timeout=timeout)
    try:
        artifact.write_text('',encoding='utf-8')
        devices=call([adb,'devices'])
        if SERIAL in devices:raise RuntimeError('Emulator serial is already in use; this script will not adopt an existing device')
        process=subprocess.Popen([str(SDK/'emulator/emulator.exe'),'-avd',AVD,'-port','5580','-no-window','-no-audio',
            '-no-snapshot','-memory','2048','-gpu','swiftshader_indirect'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**flags)
        call([adb,'-s',SERIAL,'wait-for-device'],timeout=90)
        deadline=time.monotonic()+120
        while device('shell','getprop','sys.boot_completed').strip()!='1':
            if time.monotonic()>deadline:raise RuntimeError('Owned emulator did not boot')
            time.sleep(1)
        if device('emu','avd','name').splitlines()[0].strip()!=AVD:
            raise RuntimeError('The emulator does not match the owned QA AVD')
        owns_device=True
        if device('shell','pm','list','packages','com.zing.zalo').strip():raise RuntimeError('An app already owns the fixture package; refusing to replace it')
        device('shell','settings','put','global','airplane_mode_on','1')
        device('shell','svc','wifi','disable')
        device('shell','wm','dismiss-keyguard')
        project=ROOT/'android/qa-notification-fixture'
        local=project/'local.properties'
        if not local.exists():local.write_text('sdk.dir='+SDK.as_posix()+'\n',encoding='utf-8')
        gradle=str(ROOT/'android/gradlew.bat')
        call([gradle,'-p',str(project),'assembleDebug'],cwd=ROOT/'android',timeout=240)
        call([gradle,'assembleDebug','assembleDebugAndroidTest'],cwd=ROOT/'android',timeout=240)
        device('install','-r',str(ROOT/'android/app/build/outputs/apk/debug/app-debug.apk'))
        device('install','-r',str(ROOT/'android/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk'))
        fixture_apks=list((project/'build/outputs/apk/debug').glob('*.apk'))
        if len(fixture_apks)!=1:raise RuntimeError('Expected exactly one synthetic fixture APK')
        device('install',str(fixture_apks[0]));installed=True
        device('shell','pm','grant','com.zing.zalo','android.permission.POST_NOTIFICATIONS')
        output=device('shell','am','instrument','-w','-e','class',
            'com.aura.companion.notifications.NotificationReplyInstrumentedTest',
            'com.aura.companion.test/com.aura.companion.GateAAndroidJUnitRunner',timeout=120)
        report['passed']='OK (1 test)' in output and 'FAILURES' not in output
        report['apk_sha256']=hashlib.sha256((ROOT/'android/app/build/outputs/apk/debug/app-debug.apk').read_bytes()).hexdigest()
    except Exception as error:report.update(error_type=type(error).__name__,error=str(error)[:300])
    finally:
        if installed:
            try:device('uninstall','com.zing.zalo')
            except Exception:report['fixture_cleanup_failed']=True
        if process is not None:
            if owns_device:
                try:device('emu','kill')
                except Exception:pass
            try:process.wait(timeout=20)
            except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=10)
        report['elapsed_seconds']=round(time.monotonic()-started,2)
        (ROOT/'artifacts/notification_remoteinput_native.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
