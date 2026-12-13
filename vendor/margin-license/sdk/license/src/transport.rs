//! The two HTTP calls. Anything but a 200 with a body is a failure: the
//! caller treats it as "could not reach the server".

use std::time::Duration;

/// What a POST came back with.
pub enum Reply {
    /// HTTP 200 and its body.
    Ok(String),
    /// Network error, timeout, non-200 status.
    Failed(String),
}

pub trait Transport {
    fn post(&self, path: &str, json_body: &str) -> Reply;
}

/// Blocking HTTP with a 10 second limit per call.
pub struct HttpTransport {
    base: String,
    agent: ureq::Agent,
}

impl HttpTransport {
    pub fn new(server_url: &str) -> Self {
        let config = ureq::Agent::config_builder()
            .timeout_global(Some(Duration::from_secs(10)))
            .http_status_as_error(false)
            .build();
        Self {
            base: server_url.trim_end_matches('/').to_string(),
            agent: ureq::Agent::new_with_config(config),
        }
    }
}

impl Transport for HttpTransport {
    fn post(&self, path: &str, json_body: &str) -> Reply {
        let url = format!("{}{}", self.base, path);
        match self
            .agent
            .post(&url)
            .content_type("application/json")
            .send(json_body)
        {
            Ok(mut resp) => {
                let status = resp.status().as_u16();
                let body = resp.body_mut().read_to_string().unwrap_or_default();
                if status == 200 {
                    Reply::Ok(body)
                } else {
                    Reply::Failed(format!("HTTP {status}: {body}"))
                }
            }
            Err(e) => Reply::Failed(e.to_string()),
        }
    }
}
