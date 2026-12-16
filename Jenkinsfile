// Deploys status_check.py and the outagewatch package to PROD_DIR
pipeline {
  agent any
  triggers { githubPush() }  // also tick "GitHub hook trigger for GITScm polling"
  environment {
    WEBEX_TOKEN   = credentials('webex-bot-token')   // Secret text
    WEBEX_ROOM_ID = credentials('webex-room-id')     // Secret text
    PROD_DIR      = '/var/jenkins_home/outagewatch-prod'
  }
  stages {
    stage('Checkout') {
      steps {
        sh 'rm -rf reports'  // so the Webex post never uses the last build's results
        checkout scm
      }
    }
    stage('Setup') {
      steps { sh 'mkdir -p reports && python3 -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt' }
    }
    stage('Lint') { steps { sh '.venv/bin/flake8 status_check.py ci outagewatch tests' } }
    stage('Unit tests') {
      steps { sh '.venv/bin/pytest --junitxml=reports/junit.xml' }
      post { always { junit allowEmptyResults: true, testResults: 'reports/junit.xml' } }
    }
    stage('Deploy') {
      steps {
        sh 'touch reports/deploy-started'  // tells announce.py that production may have changed
        sh 'python3 -m venv $PROD_DIR/venv && $PROD_DIR/venv/bin/pip install -q -r requirements.txt'
        // build/ and egg-info survive between builds and could reinstall a deleted probe
        sh 'rm -rf build outagewatch.egg-info'
        sh '$PROD_DIR/venv/bin/pip install -q --force-reinstall --no-deps .'
        sh 'cp status_check.py targets.json $PROD_DIR/'
      }
    }
    stage('Smoke run') {
      steps {
        sh '$PROD_DIR/venv/bin/python $PROD_DIR/status_check.py | tee reports/smoke.txt'
        // Run from PROD_DIR so Python uses the installed package, not this checkout.
        // No pipe here: a pipe would hide a broken probe's exit code.
        sh 'cd $PROD_DIR && venv/bin/python -m outagewatch --targets targets.json --json > "$WORKSPACE/reports/readings.json"'
        sh 'cat reports/readings.json'
      }
    }
  }
  post {
    success { sh 'python3 ci/announce.py --status SUCCESS' }
    failure { sh 'python3 ci/announce.py --status FAILURE' }
  }
}
