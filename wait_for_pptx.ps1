 = "C:\Users\AmitSinghMAQSoftware\.gemini\antigravity\brain\975990a8-7ff8-4adb-877e-eb70c2fe0c66\.system_generated\tasks\task-3142.log"
while (True) {
    if (Test-Path ) {
         = Get-Content  -Tail 100 2>
         =  | Select-String -Pattern ""temp_path": "(.*\.pptx)""
        if () {
             = .Matches[0].Groups[1].Value
            Write-Host "FOUND_PPTX: "
            exit 0
        }
    }
    Start-Sleep -Seconds 5
}
