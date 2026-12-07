use std::io;

use tokio::process::{Child, Command};

/// Win32 creation flag suppressing any transient console window for headless subprocesses.
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Applies platform-specific headless subprocess creation flags (e.g. `CREATE_NO_WINDOW` on Windows).
pub fn configure_background_command(cmd: &mut Command) {
    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(not(windows))]
    {
        let _ = cmd;
    }
}

#[cfg(windows)]
mod platform {
    use std::{ffi::c_void, io};

    use tokio::process::Child;

    type Handle = *mut c_void;

    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS: u32 = 9;
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;

    #[repr(C)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: u32,
        affinity: usize,
        priority_class: u32,
        scheduling_class: u32,
    }

    #[repr(C)]
    struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    unsafe extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *const c_void, lp_name: *const u16) -> Handle;
        fn SetInformationJobObject(
            h_job: Handle,
            job_object_information_class: u32,
            lp_job_object_information: *const c_void,
            cb_job_object_information_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: Handle, h_process: Handle) -> i32;
        fn CloseHandle(h_object: Handle) -> i32;
    }

    /// Windows Job Object configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
    pub struct JobObject {
        handle: Handle,
    }

    // SAFETY: A Win32 kernel Job Object handle is process-global and thread-safe for
    // `AssignProcessToJobObject` and `CloseHandle` across threads.
    unsafe impl Send for JobObject {}
    // SAFETY: No unsynchronized interior mutation occurs through `&JobObject`.
    unsafe impl Sync for JobObject {}

    impl JobObject {
        pub fn create_kill_on_close() -> io::Result<Self> {
            // SAFETY: Null pointers request an unnamed Job Object with default security attributes.
            let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }

            // SAFETY: `JobObjectExtendedLimitInformation` is a plain C struct where all-zeroes is valid.
            let mut info: JobObjectExtendedLimitInformation = unsafe { std::mem::zeroed() };
            info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            // SAFETY: `handle` is valid and `info` matches `JobObjectExtendedLimitInformation` size.
            let ok = unsafe {
                SetInformationJobObject(
                    handle,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                    (&raw const info).cast::<c_void>(),
                    std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
                )
            };
            if ok == 0 {
                let err = io::Error::last_os_error();
                // SAFETY: `handle` was successfully created above and is being cleaned up on failure.
                unsafe { CloseHandle(handle) };
                return Err(err);
            }

            Ok(Self { handle })
        }

        pub fn assign_child(&self, child: &Child) -> io::Result<()> {
            let Some(proc_handle) = child.raw_handle() else {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "child process handle is no longer available",
                ));
            };
            // SAFETY: `self.handle` and `proc_handle` are valid Win32 kernel handles owned by this process.
            let ok = unsafe { AssignProcessToJobObject(self.handle, proc_handle.cast::<c_void>()) };
            if ok == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                // SAFETY: `self.handle` was created by `CreateJobObjectW` and has not been closed yet.
                unsafe { CloseHandle(self.handle) };
                self.handle = std::ptr::null_mut();
            }
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use std::io;

    use tokio::process::Child;

    /// Non-Windows no-op Job Object stub.
    pub struct JobObject;

    impl JobObject {
        pub fn create_kill_on_close() -> io::Result<Self> {
            Ok(Self)
        }

        pub fn assign_child(&self, _child: &Child) -> io::Result<()> {
            Ok(())
        }
    }
}

pub use platform::JobObject;

/// Creates a kill-on-close Job Object and binds the spawned child process to it.
pub fn attach_kill_on_close(child: &Child) -> io::Result<JobObject> {
    let job = JobObject::create_kill_on_close()?;
    job.assign_child(child)?;
    Ok(job)
}
