import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fetchProjects,
  fetchProject,
  createProject,
  updateProject,
  deleteProject,
} from '../src/lib/api.js';

// Setup Mock Fetch Environment
const originalFetch = global.fetch;

test.afterEach(() => {
  global.fetch = originalFetch;
});

test('1. fetchProjects - returns projects array directly from canonical API response', async () => {
  const mockProjects = [
    { project_id: 'proj_1', name: 'Alpha Project', hardware_preference: 'auto' },
    { project_id: 'proj_2', name: 'Beta Project', hardware_preference: 'gpu' },
  ];

  global.fetch = async (url) => {
    assert.match(url, /\/api\/projects$/);
    return {
      ok: true,
      status: 200,
      json: async () => ({ projects: mockProjects }),
    };
  };

  const result = await fetchProjects();
  assert(Array.isArray(result), 'Result must be an Array');
  assert.equal(result.length, 2);

  // Verify projects.map is a function and executes
  const mapped = result.map((p) => p.name);
  assert.deepEqual(mapped, ['Alpha Project', 'Beta Project']);

  // Verify updated.find is a function and executes
  const found = result.find((p) => p.project_id === 'proj_1');
  assert.equal(found?.name, 'Alpha Project');
});

test('2. fetchProjects - rejects malformed response without projects array', async () => {
  // Test object with "data" instead of "projects"
  global.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ data: [{ project_id: 'proj_bad' }] }),
  });

  await assert.rejects(
    async () => {
      await fetchProjects();
    },
    (err) => {
      assert.equal(err.code, 'MALFORMED_API_RESPONSE');
      assert.match(err.message, /expected an object with a 'projects' array/);
      return true;
    }
  );

  // Test array returned directly instead of canonical { projects: [...] }
  global.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => [{ project_id: 'proj_bad' }],
  });

  await assert.rejects(
    async () => {
      await fetchProjects();
    },
    (err) => {
      assert.equal(err.code, 'MALFORMED_API_RESPONSE');
      return true;
    }
  );
});

test('3. fetchProjects - preserves HTTP error status without masking as empty array', async () => {
  global.fetch = async () => ({
    ok: false,
    status: 500,
    json: async () => ({ detail: { code: 'INTERNAL_DB_ERROR', message: 'SQLite database locked' } }),
  });

  await assert.rejects(
    async () => {
      await fetchProjects();
    },
    (err) => {
      assert.equal(err.code, 'INTERNAL_DB_ERROR');
      assert.equal(err.message, 'SQLite database locked');
      assert.equal(err.status, 500);
      return true;
    }
  );
});

test('4. createProject - returns canonical project object and validates name', async () => {
  // 4a: Validation on empty name
  await assert.rejects(
    async () => {
      await createProject({ name: '   ' });
    },
    (err) => {
      assert.equal(err.code, 'INVALID_PROJECT_NAME');
      return true;
    }
  );

  // 4b: Canonical creation response
  const createdRecord = {
    project_id: 'proj_new_123',
    name: 'New Viral Campaign',
    folder_path: 'C:\\Videos\\Projects\\proj_new_123',
    hardware_preference: 'auto',
    default_clip_count: 3,
  };

  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/projects$/);
    assert.equal(options.method, 'POST');
    const body = JSON.parse(options.body);
    assert.equal(body.name, 'New Viral Campaign');
    return {
      ok: true,
      status: 201,
      json: async () => createdRecord,
    };
  };

  const result = await createProject({ name: 'New Viral Campaign' });
  assert.equal(result.project_id, 'proj_new_123');
  assert.equal(result.name, 'New Viral Campaign');

  // Verify that updated.find works with the returned object
  const projectList = [createdRecord];
  const target = projectList.find((p) => p.project_id === result.project_id);
  assert.equal(target?.name, 'New Viral Campaign');
});
test('4c. fetchProject - returns single project record by id', async () => {
  const record = { project_id: 'proj_xyz', name: 'XYZ Project' };
  global.fetch = async (url) => {
    assert.match(url, /\/api\/projects\/proj_xyz$/);
    return {
      ok: true,
      status: 200,
      json: async () => record,
    };
  };

  const res = await fetchProject('proj_xyz');
  assert.equal(res.project_id, 'proj_xyz');
  assert.equal(res.name, 'XYZ Project');
});

test('5. updateProject - returns updated project record and handles 404', async () => {
  const updatedRecord = {
    project_id: 'proj_1',
    name: 'Renamed Alpha Project',
    hardware_preference: 'gpu',
  };

  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/projects\/proj_1$/);
    assert.equal(options.method, 'PATCH');
    return {
      ok: true,
      status: 200,
      json: async () => updatedRecord,
    };
  };

  const result = await updateProject('proj_1', { name: 'Renamed Alpha Project' });
  assert.equal(result.name, 'Renamed Alpha Project');

  // Test 404
  global.fetch = async () => ({
    ok: false,
    status: 404,
    json: async () => ({ detail: { code: 'PROJECT_NOT_FOUND', message: 'Project not found' } }),
  });

  await assert.rejects(
    async () => {
      await updateProject('proj_missing', { name: 'Any' });
    },
    (err) => {
      assert.equal(err.code, 'PROJECT_NOT_FOUND');
      return true;
    }
  );
});

test('6. deleteProject - returns deletion response', async () => {
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/projects\/proj_to_delete$/);
    assert.equal(options.method, 'DELETE');
    return {
      ok: true,
      status: 200,
      json: async () => ({ status: 'deleted', project_id: 'proj_to_delete' }),
    };
  };

  const result = await deleteProject('proj_to_delete');
  assert.equal(result.status, 'deleted');
  assert.equal(result.project_id, 'proj_to_delete');
});

test('7. Hotfix Verification: updated.find and projects.map never throw TypeError', async () => {
  // Mock API returning canonical list
  global.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({
      projects: [
        { project_id: 'proj_100', name: 'Test 100' },
        { project_id: 'proj_101', name: 'Test 101' },
      ],
    }),
  });

  // Emulate refreshProjects
  const list = await fetchProjects();
  let projectsState = list;

  // Verify projectsState.map is callable without TypeError
  assert.doesNotThrow(() => {
    const rendered = projectsState.map((p) => p.name);
    assert.equal(rendered.length, 2);
  });

  // Emulate handleCreateProjectSubmit
  const created = { project_id: 'proj_102', name: 'Test 102' };
  const updated = [...list, created];

  // Verify updated.find is callable without TypeError
  assert.doesNotThrow(() => {
    const target = updated.find((p) => p.project_id === created.project_id) || created;
    assert.equal(target.project_id, 'proj_102');
  });
});
