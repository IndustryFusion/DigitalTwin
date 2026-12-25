/* eslint-disable no-useless-constructor */
/**
* Copyright (c) 2021, 2023 Intel Corporation
*
* Licensed under the Apache License, Version 2.0 (the "License");
* you may not use this file except in compliance with the License.
* You may obtain a copy of the License at
*
*    http://www.apache.org/licenses/LICENSE-2.0
*
* Unless required by applicable law or agreed to in writing, software
* distributed under the License is distributed on an "AS IS" BASIS,
* WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
* See the License for the specific language governing permissions and
* limitations under the License.
*/

const assert = require('chai').assert;
const rewire = require('rewire');
const chai = require('chai');
global.should = chai.should();

let fileToTest = '../lib/authService/authenticate.js';

const PUBLISH = '2';

describe(fileToTest, function () {
  const ToTest = rewire(fileToTest);
  class Logger {
    info () {}
    debug () {}
    warn () {}
  };
  class Cache {
    init () {}
  };
  ToTest.__set__('Logger', Logger);
  ToTest.__set__('Cache', Cache);
  it('Shall verify and decode token successfully', function (done) {
    const decodedToken = { sub: '1234' };
    const config = {};
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.resolve({
            access_token: {
              content: decodedToken
            }
          });
        }
      }
    };
    auth.verifyAndDecodeToken('ex1123').then(result => {
      assert.equal(decodedToken, result, 'Wrong decoded Token');
      done();
    }).catch(err => {
      done(err);
    });
  });
  it('Shall test initialize', function (done) {
    const config = {
      keycloak: {
        mqttAuthService: {}
      },
      mqtt: {
        clientSecretVariable: 'CLIENTSECRETVARIABLE'
      }
    };
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    class Keycloak {
    }
    const process = {
      env: {
        CLIENTSECRETVARIABLE: 'CLIENTSECRETVARIABLE'
      }
    };
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('process', process);
    auth.initialize().then(() => {
      done();
    }).catch(err => {
      done(err);
    });
  });
  it('Shall verify and decode token unsuccessfully', function (done) {
    const message = 'No valid token';
    const config = {};
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.reject(message);
        }
      }
    };
    auth.verifyAndDecodeToken('ex1123').then(result => {
      assert.equal(result, null, 'Wrong verfication result');
      done();
    }).catch(err => {
      done(err);
    });
  });
  it('Shall authenticate super user', function (done) {
    const Authenticate = ToTest.__get__('Authenticate');
    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      },
      cache: {
        port: 1432,
        host: 'cacheHost'
      }
    };
    const auth = new Authenticate(config);

    const req = {
      body: {
        username: 'username',
        password: 'password'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow', is_superuser: 'false' });
        done();
      }
    };
    auth.authenticate(req, res);
  });
  it('Authentication shall successfully validate a token', function (done) {
    const decodedToken = {
      sub: 'deviceId',
      iss: 'http://keycloak-url/auth/realms/realmId',
      type: 'device',
      device_id: 'deviceId'
    };
    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const req = {
      body: {
        username: 'deviceId',
        password: 'token'
      }
    };
    const res = {
      sendStatus: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        done();
      }
    };
    class Cache {
      setValue (key, valueKey, value) {
        key.should.equal('realmId/deviceId');
        valueKey.should.equal('acl');
        value.should.equal('true');
      }
    }
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.resolve({
            access_token: {
              content: decodedToken
            }
          });
        }
      }
    };

    auth.verifyAndDecodeToken = function () {
      return decodedToken;
    };
    auth.authenticate(req, res);
    done();
  });
  it('Shall authenticate super user', function (done) {
    const Authenticate = ToTest.__get__('Authenticate');
    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      },
      cache: {
        port: 1432,
        host: 'cacheHost'
      }
    };
    const auth = new Authenticate(config);

    const req = {
      body: {
        username: 'username',
        password: 'password'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow', is_superuser: 'false' });
        done();
      }
    };
    auth.authenticate(req, res);
  });
  it('Reject token with admin name as deviceId', function (done) {
    const decodedToken = {
      deviceId: 'username',
      iss: 'http://keycloak-url/auth/realms/realmId',
      type: 'device'
    };
    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const req = {
      body: {
        username: 'username',
        password: 'token'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.resolve({
            access_token: {
              content: decodedToken
            }
          });
        }
      }
    };
    auth.verifyAndDecodeToken = function () {
      return decodedToken;
    };
    auth.authenticate(req, res);
  });

  it('Authentication shall detect wrong deviceId in username', function (done) {
    const decodedToken = {
      sub: 'deviceId',
      deviceId: 'deviceId',
      iss: 'http://keycloak-url/auth/realms/realmId',
      type: 'device'
    };

    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const req = {
      body: {
        username: 'wrongDeviceId',
        password: 'password'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.resolve({
            access_token: {
              content: decodedToken
            }
          });
        }
      }
    };

    auth.authenticate(req, res);
  });
  it('Test verifyAndDecodeToken', function (done) {
    const token = 'token';
    const decodedToken = {
      sub: 'deviceId',
      deviceId: 'deviceId',
      iss: 'http://keycloak-url/auth/realms/realmId',
      type: 'device'
    };

    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => {
          return Promise.resolve({
            access_token: {
              content: decodedToken
            }
          });
        }
      }
    };
    auth.verifyAndDecodeToken(token).then(result => result.should.deep.equal(decodedToken));
    done();
  });

  it('Factory user with Factory-Admin role shall be authenticated', function (done) {
    const decodedToken = {
      iss: 'http://keycloak-url/auth/realms/iff',
      resource_access: {
        scorpio: {
          roles: ['Factory-Admin']
        }
      }
    };
    const config = {
      mqtt: {
        adminUsername: 'admin',
        adminPassword: 'password'
      }
    };
    const cacheEntries = {};
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue (key, valueKey, value) {
        if (!cacheEntries[key]) cacheEntries[key] = {};
        cacheEntries[key][valueKey] = value;
      }
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'realm_user', password: 'token', clientid: 'clientid-factory' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow', is_superuser: 'false' });
        assert.equal(cacheEntries['_factory_reader/clientid-factory'].acl, 'clientid-factory');
        assert.equal(cacheEntries['_factory_reader/clientid-factory'].realm, 'iff');
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('Factory user with Factory-Reader role shall be authenticated', function (done) {
    const decodedToken = {
      iss: 'http://keycloak-url/auth/realms/iff',
      resource_access: {
        scorpio: {
          roles: ['Factory-Reader']
        }
      }
    };
    const config = {
      mqtt: {
        adminUsername: 'admin',
        adminPassword: 'password'
      }
    };
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue () {}
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'realm_user', password: 'token', clientid: 'clientid-factory' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow', is_superuser: 'false' });
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('User without factory roles shall be rejected by device validation', function (done) {
    const decodedToken = {
      iss: 'http://keycloak-url/auth/realms/iff',
      resource_access: {
        scorpio: {
          roles: ['some-other-role']
        }
      }
    };
    const config = {
      mqtt: {
        adminUsername: 'admin',
        adminPassword: 'password'
      }
    };
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue () {}
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'realm_user', password: 'token', clientid: 'clientid-1' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('Null/invalid token shall be rejected with deny', function (done) {
    const config = {
      mqtt: { adminUsername: 'admin', adminPassword: 'password' }
    };
    const Cache = class {
      init () {}
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.reject(new Error('invalid token'))
      }
    };
    const req = {
      body: { username: 'deviceId', password: 'bad-token', clientid: 'clientid-1' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('Factory user with empty iss shall be denied (no realm derivable)', function (done) {
    const decodedToken = {
      iss: '',
      resource_access: { scorpio: { roles: ['Factory-Admin'] } }
    };
    const config = {
      mqtt: { adminUsername: 'admin', adminPassword: 'password' }
    };
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue () {}
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'realm_user', password: 'token', clientid: 'clientid-1' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('Device with tainted device_id shall be denied', function (done) {
    const decodedToken = {
      iss: 'http://keycloak-url/auth/realms/iff',
      device_id: 'tainted-device',
      gateway: 'someGateway'
    };
    const config = {
      mqtt: {
        adminUsername: 'admin',
        adminPassword: 'password',
        tainted: 'tainted-device'
      }
    };
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue () {}
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'tainted-device', password: 'token', clientid: 'clientid-1' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    auth.authenticate(req, res);
  });

  it('Valid device with subdevice_ids shall be authenticated and subdevices cached', function (done) {
    const decodedToken = {
      iss: 'http://keycloak-url/auth/realms/iff',
      device_id: 'deviceId',
      gateway: 'gatewayId',
      subdevice_ids: JSON.stringify(['subdevice1', 'subdevice2'])
    };
    const config = {
      mqtt: {
        adminUsername: 'admin',
        adminPassword: 'password',
        tainted: 'tainted-device'
      }
    };
    const cachedKeys = {};
    const Cache = class {
      init () {}
      async deleteKeysWithValue () {}
      async setValue (key, valueKey, value) {
        cachedKeys[key] = { valueKey, value };
      }
    };
    ToTest.__set__('Cache', Cache);
    const Authenticate = ToTest.__get__('Authenticate');
    const auth = new Authenticate(config);
    auth.keycloakAdapter = {
      grantManager: {
        createGrant: () => Promise.resolve({ access_token: { content: decodedToken } })
      }
    };
    const req = {
      body: { username: 'deviceId', password: 'token', clientid: 'clientid-1' }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow', is_superuser: 'false' });
        assert.ok(cachedKeys['iff/subdevice1'], 'subdevice1 should be in cache');
        assert.ok(cachedKeys['iff/subdevice2'], 'subdevice2 should be in cache');
        assert.ok(cachedKeys['iff/deviceId'], 'main device should be in cache');
        done();
      }
    };
    auth.authenticate(req, res);
  });
});

fileToTest = '../lib/authService/acl.js';

describe(fileToTest, function () {
  const ToTest = rewire(fileToTest);
  class Logger {
    info () {}
    debug () {}
    warn () {}
  };
  class Cache {};
  ToTest.__set__('Logger', Logger);
  ToTest.__set__('Cache', Cache);
  it('Shall give access control to superuser', function (done) {
    const config = {
      mqtt: {
        adminUsername: 'superuser',
        adminPassword: 'password'
      }
    };

    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'superuser',
        topic: 'topic',
        clientid: 'clientid',
        action: 'publish'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Shall give access control to SparkPlugB device', function (done) {
    const Cache = class Acl {
      constructor () {}
      getValue (subtopic, key) {
        assert.equal(aidSlashDid, subtopic, 'Wrong accountId/did subtopic');
        assert.equal(key, 'acl', 'Wrong key value');
        return 'clientid';
      }
    };
    ToTest.__set__('Cache', Cache);
    const aidSlashDid = 'accountId/deviceId';

    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'deviceId',
        clientid: 'clientid',
        action: 'publish',
        topic: 'spBv1.0/accountId/DBIRTH/eonID/deviceId'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Shall deny access control to SparkPlugB device whose id contains a slash', function (done) {
    // The device is permitted under its full id, as authenticate.js stores it. The topic splits the id at
    // the slash, so the lookup misses it. See openspec contract opcua-live-data: entity IDs must not contain a /.
    const Cache = class Acl {
      constructor () {}
      getValue (subtopic, key) {
        assert.equal(key, 'acl', 'Wrong key value');
        return subtopic === 'accountId/urn:device/1' ? 'clientid' : undefined;
      }
    };
    ToTest.__set__('Cache', Cache);

    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'urn:device/1',
        clientid: 'clientid',
        topic: 'spBv1.0/accountId/DDATA/eonID/urn:device/1'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Shall deny access control to device with wrong access', function (done) {
    const Cache = class Acl {
      constructor () {}
      getValue (subtopic, key) {
        assert.equal(aidSlashDid, subtopic, 'Wrong accountId/did subtopic');
        assert.equal(key, 'acl', 'Wrong key value');
        return true;
      }
    };
    ToTest.__set__('Cache', Cache);
    const aidSlashDid = 'accountId/deviceId';

    const config = {
      mqtt: {
        adminUsername: 'username',
        adminPassword: 'password'
      }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'deviceId',
        topic: 'server/accountId/DCMD/gatewayId/deviceId',
        access: PUBLISH
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });
  it('Shall deny access control to device with wrong username', function (done) {
    const Cache = class Acl {
      constructor () {}

      getValue (subtopic, key) {
        assert.equal(key, 'acl', 'Wrong key value');
        return false;
      }
    };

    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: {
        adminUsername: 'superuser',
        adminPassword: 'password'
      }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'username',
        topic: 'spBv1.0/accountId/DBIRTH/eonID/deviceId'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be allowed to subscribe to arbitrary SparkplugB topic', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        topic: 'spBv1.0/iff/DDATA/anygateway/anydevice',
        action: 'subscribe'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'allow' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be denied to publish to SparkplugB topic', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        topic: 'spBv1.0/iff/DDATA/anygateway/anydevice',
        action: 'publish'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be denied access to topic in a different realm', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        topic: 'spBv1.0/other-realm/DDATA/anygateway/anydevice',
        action: 'subscribe'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be denied when action is not provided', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        topic: 'spBv1.0/iff/DDATA/anygateway/anydevice'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be denied to subscribe to an arbitrary non-SparkplugB topic', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        action: 'subscribe',
        topic: 'scorpio-test'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Factory user shall be denied to publish to an arbitrary non-SparkplugB topic', function (done) {
    const Cache = class {
      constructor () {}
      async getValue (key, valueKey) {
        if (key === '_factory_reader/clientid' && valueKey === 'realm') return 'iff';
        return undefined;
      }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        action: 'publish',
        topic: 'scorpio-test'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });

  it('Non-factory user shall be denied on non-SparkplugB topic', function (done) {
    const Cache = class {
      constructor () {}
      async getValue () { return undefined; }
    };
    ToTest.__set__('Cache', Cache);
    const config = {
      mqtt: { adminUsername: 'superuser', adminPassword: 'password' }
    };
    const Acl = ToTest.__get__('Acl');
    const acl = new Acl(config);
    const req = {
      query: {
        username: 'realm_user',
        clientid: 'clientid',
        action: 'subscribe',
        topic: 'scorpio-test'
      }
    };
    const res = {
      status: function (status) {
        assert.equal(status, 200, 'Received wrong status');
        return this;
      },
      json: function (resultObj) {
        resultObj.should.deep.equal({ result: 'deny' });
        done();
      }
    };
    acl.acl(req, res);
  });
});

describe(fileToTest + ': the topics of subscription notifications (#1369)', function () {
  const ToTest = rewire(fileToTest);
  class Logger {
    info () {}
    debug () {}
    warn () {}
  };
  // a client signed in with a Factory-* token of realm iff, and a device client
  class Cache {
    async getValue (key, valueKey) {
      if (key === '_factory_reader/factory-client' && valueKey === 'realm') return 'iff';
      if (key === 'iff/testdevice' && valueKey === 'acl') return 'device-client';
      return undefined;
    }
  };
  ToTest.__set__('Logger', Logger);
  ToTest.__set__('Cache', Cache);
  const Acl = ToTest.__get__('Acl');

  function decide (topic, action, mqtt = {}, clientid = 'factory-client') {
    const acl = new Acl({ mqtt: Object.assign({ adminUsername: 'superuser' }, mqtt) });
    return new Promise((resolve) => {
      const res = {
        status (status) {
          assert.equal(status, 200, 'Received wrong status');
          return this;
        },
        json (resultObj) { resolve(resultObj.result); }
      };
      acl.acl({ query: { username: 'realm_user', clientid, action, topic } }, res);
    });
  }

  const cases = [
    // Sparkplug: unchanged
    ['subscribe', 'spBv1.0/iff/DDATA/testgateway/testdevice', 'allow', 'Sparkplug subscribe in its own realm'],
    ['subscribe', 'spBv1.0/other/DDATA/testgateway/testdevice', 'deny', 'Sparkplug subscribe in another realm'],
    ['publish', 'spBv1.0/iff/DDATA/testgateway/testdevice', 'deny', 'Sparkplug publish'],
    // the notification prefix of its own realm
    ['publish', 'notifications/iff/xana-explorer/0123abcd', 'allow', 'publish on a notification topic of its realm'],
    ['subscribe', 'notifications/iff/xana-explorer/0123abcd', 'allow', 'subscribe to a notification topic of its realm'],
    ['subscribe', 'notifications/iff/#', 'allow', 'subscribe with a wildcard below its realm'],
    ['subscribe', 'notifications/iff/+/0123abcd', 'allow', 'subscribe with a level wildcard below its realm'],
    // anything else
    ['publish', 'scorpio-test', 'deny', 'publish on an arbitrary topic'],
    ['subscribe', 'scorpio-test', 'deny', 'subscribe to an arbitrary topic'],
    ['subscribe', 'iff/notifications/x', 'deny', 'subscribe outside the notification prefix'],
    ['publish', 'notifications/other/xana-explorer/0123abcd', 'deny', 'publish on the notification topic of another realm'],
    ['subscribe', 'notifications/other/#', 'deny', 'subscribe to the notifications of another realm'],
    ['subscribe', 'notifications/+/x', 'deny', 'a wildcard in place of the realm'],
    ['subscribe', 'notifications/#', 'deny', 'a wildcard over every realm'],
    ['publish', 'notifications/iff', 'deny', 'the realm level alone, with no topic below it'],
    ['publish', 'notifications/iff/', 'deny', 'an empty level below the realm'],
    ['publish', 'notifications/iff//x', 'deny', 'an empty level inside the topic'],
    ['subscribe', 'notifications', 'deny', 'the prefix alone'],
    ['publish', 'notification/iff/x', 'deny', 'a prefix that only resembles it'],
    // the legacy prefix during XANA's move: exact topics only
    ['publish', 'xana/explorer/0123abcd0123abcd0123abcd0123abcd', 'allow', 'publish on a legacy notification topic'],
    ['subscribe', 'xana/explorer/0123abcd0123abcd0123abcd0123abcd', 'allow', 'subscribe to a legacy notification topic'],
    ['subscribe', 'xana/explorer/#', 'deny', 'a wildcard under the legacy prefix (it carries no realm)'],
    ['subscribe', 'xana/explorer/+', 'deny', 'a level wildcard under the legacy prefix'],
    ['publish', 'xana/explorer/', 'deny', 'the legacy prefix alone'],
    ['publish', 'xana/explorerx/0123abcd', 'deny', 'a topic that only starts like the legacy prefix'],
    // an action that is neither
    [undefined, 'notifications/iff/x', 'deny', 'no action']
  ];
  for (const [action, topic, expected, what] of cases) {
    it(`a Factory-* client: ${what} (${action} ${topic}) is ${expected === 'allow' ? 'allowed' : 'denied'}`, async function () {
      (await decide(topic, action)).should.equal(expected);
    });
  }

  it('a device client gets no notification topic', async function () {
    (await decide('notifications/iff/x', 'subscribe', {}, 'device-client')).should.equal('deny');
  });

  it('the prefix and the legacy prefixes come from the configuration', async function () {
    const mqtt = { notificationTopicPrefix: 'ngsild', legacyNotificationTopicPrefixes: ['old/'] };
    (await decide('ngsild/iff/x', 'publish', mqtt)).should.equal('allow');
    (await decide('notifications/iff/x', 'publish', mqtt)).should.equal('deny');
    (await decide('old/x', 'publish', mqtt)).should.equal('allow');
    (await decide('xana/explorer/x', 'publish', mqtt)).should.equal('deny');
  });

  // A parameter given twice in the query arrives as an array, topic[x]=… as an
  // object; neither is decided on as if it were the string (code scanning
  // js/type-confusion-through-parameter-tampering).
  function decideQuery (query) {
    const acl = new Acl({ mqtt: { adminUsername: 'superuser' } });
    return new Promise((resolve, reject) => {
      const res = {
        status (status) {
          assert.equal(status, 200, 'Received wrong status');
          return this;
        },
        json (resultObj) { resolve(resultObj.result); }
      };
      Promise.resolve(acl.acl({ query }, res)).catch(reject);
    });
  }
  const valid = { username: 'realm_user', clientid: 'factory-client', action: 'publish', topic: 'notifications/iff/x' };
  const tampered = [
    ['topic', ['notifications/iff/x']],
    ['topic', ['notifications/iff/x', 'notifications/iff/y']],
    ['topic', { startsWith: 'x' }],
    ['topic', undefined],
    ['clientid', ['factory-client']],
    ['clientid', { 0: 'factory-client' }],
    ['action', ['publish']],
    ['username', ['realm_user']]
  ];
  for (const [name, value] of tampered) {
    it(`a ${name} that is not a string (${JSON.stringify(value)}) is denied`, async function () {
      (await decideQuery(Object.assign({}, valid, { [name]: value }))).should.equal('deny');
    });
  }

  it('the superuser is recognised only by its name as a string', async function () {
    (await decideQuery(Object.assign({}, valid, { username: 'superuser' }))).should.equal('allow');
    (await decideQuery(Object.assign({}, valid, { username: ['superuser'] }))).should.equal('deny');
  });

  // isNotificationTopic decides on a string only, whoever calls it: a topic
  // that is not one is no notification topic, and nothing is called on it.
  for (const topic of [['xana/explorer/0123abcd'], ['notifications/iff/x'], { startsWith: () => true, length: 99 },
    undefined, null, 42]) {
    it(`isNotificationTopic refuses a topic that is not a string (${JSON.stringify(topic)})`, function () {
      const acl = new Acl({ mqtt: { adminUsername: 'superuser' } });
      acl.isNotificationTopic(topic, 'iff').should.equal(false);
    });
  }
  it('isNotificationTopic refuses a realm that is not a string', function () {
    const acl = new Acl({ mqtt: { adminUsername: 'superuser' } });
    acl.isNotificationTopic('notifications/iff/x', ['iff']).should.equal(false);
    acl.isNotificationTopic('notifications/iff/x', 'iff').should.equal(true);
  });

  // The same requests as they reach the bridge: through Express's query parser,
  // which turns a repeated parameter into an array and topic[x]=… into an object.
  describe('over HTTP, through the query parser', function () {
    const express = require('express');
    const http = require('http');
    let server;
    let port;
    before(function (done) {
      const app = express();
      const acl = new Acl({ mqtt: { adminUsername: 'superuser' } });
      app.get('/acl', (req, res) => { acl.acl(req, res); });
      server = app.listen(0, '127.0.0.1', () => { port = server.address().port; done(); });
    });
    after(function (done) { server.close(done); });
    function get (query) {
      return new Promise((resolve, reject) => {
        http.get(`http://127.0.0.1:${port}/acl?${query}`, (res) => {
          let body = '';
          res.on('data', (chunk) => { body += chunk; });
          res.on('end', () => resolve({ status: res.statusCode, result: JSON.parse(body).result }));
        }).on('error', reject);
      });
    }
    const base = 'username=realm_user&clientid=factory-client&action=publish';
    const queries = [
      ['a topic', 'topic=notifications%2Fiff%2Fx', 'allow'],
      ['a legacy topic', 'topic=xana%2Fexplorer%2F0123abcd', 'allow'],
      ['a topic given twice', 'topic=xana%2Fexplorer%2Fa&topic=xana%2Fexplorer%2Fb', 'deny'],
      ['topic[]=', 'topic[]=xana%2Fexplorer%2F0123abcd', 'deny'],
      ['topic[x]=', 'topic[x]=xana%2Fexplorer%2F0123abcd', 'deny'],
      ['topic[length]=', 'topic[length]=99&topic[0]=x', 'deny'],
      ['a clientid given twice', 'topic=notifications%2Fiff%2Fx', 'deny', 'clientid=factory-client&clientid=x']
    ];
    for (const [what, topic, expected, extra] of queries) {
      it(`${what} is ${expected === 'allow' ? 'allowed' : 'denied'}, and the bridge keeps answering`, async function () {
        const query = extra ? `username=realm_user&action=publish&${extra}&${topic}` : `${base}&${topic}`;
        (await get(query)).should.deep.equal({ status: 200, result: expected });
        (await get(`${base}&topic=notifications%2Fiff%2Fx`)).result.should.equal('allow');
      });
    }
  });

  it('an empty legacy list leaves only the notification prefix', async function () {
    const mqtt = { legacyNotificationTopicPrefixes: [] };
    (await decide('xana/explorer/0123abcd', 'publish', mqtt)).should.equal('deny');
    (await decide('notifications/iff/x', 'publish', mqtt)).should.equal('allow');
  });
});
