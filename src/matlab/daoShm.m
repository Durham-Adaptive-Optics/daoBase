classdef daoShm < handle
    % A handle: its SHM is closed once, by close() or when the last reference
    % to it is cleared (delete), which frees its semaphore for other readers.
    properties (Access = public)
        ImagePtr % Pointer to the IMAGE structure returned by daoShmInit
    end
    
    methods
        function obj = daoShm(name, data)
            % Constructor
            %   obj = daoShm(name, [data]) initializes a daoShm object and the
            %   associated IMAGE structure.
            %
            %   Parameters:
            %   name - Name of the IMAGE structure.
            %   data (optional) - Data to initialize the IMAGE structure.

            if nargin < 1 || nargin > 2
                error('Invalid number of input arguments.');
            end

            % Set default values for optional parameter
            if nargin < 2
                data = [];
            end

            % Call the init method to initialize the IMAGE structure
            obj = obj.init(name, data);
        end
        
        function obj = init(obj, name, data)
            % INIT Initialize an IMAGE structure.
            %   obj = obj.init(name, [data]) initializes an IMAGE structure using
            %   the specified parameters.
            %
            %   Parameters:
            %   name - Name  IMAGE structure.
            %   data (optional) - Data to initialize the IMAGE structure.

            if nargin < 2 || nargin > 3
                error('Invalid number of input arguments.');
            end

            % Set default values for optional parameter
            if nargin < 3
                % Call the MEX function to initialize the IMAGE structure
                obj.ImagePtr = daomex('shm_init', name);
            else
                obj.ImagePtr = daomex('shm_init', name, data);
            end

        end
        
        function data = get_data(obj, check, semNb)
            % GET_DATA Get data from the IMAGE structure.
            %   data = obj.get_data([check, semNb]) retrieves data from
            %   the initialized IMAGE structure.
            %
            %   Parameters (optional):
            %   check - Whether to wait for semaphore (logical).
            %   semNb - Semaphore number (integer); -1 (default): one of
            %           this object's own, no other reader waits on it.

            if nargin < 2
                check = false; % Default: false
            end
            if nargin < 3
                semNb = -1; % Default: this object's own semaphore
            end

            % Call the MEX function to get data from the IMAGE structure
            data = daomex('get_data', obj.ImagePtr, check, semNb);
        end
        
        function set_data(obj, data)
            % SET_DATA Set data in the IMAGE structure.
            %   obj.set_data(data) sets data in the initialized IMAGE structure.
            %
            %   Parameters:
            %   data - Data to set in the IMAGE structure.
            
            if nargin < 2
                error('Missing data argument.');
            end

            % Call the MEX function to set data in the IMAGE structure
            daomex('set_data', obj.ImagePtr, data);
        end
        
        function counter = get_counter(obj)
            % GET_COUNTER Get the counter value from the IMAGE structure.
            %   counter = obj.get_counter() retrieves the counter value from
            %   the initialized IMAGE structure.

            % Call the MEX function to get the counter value from the IMAGE structure
            counter = daomex('get_counter', obj.ImagePtr);
        end

        % Following a pipeline restart (the SHM removed and made again): a SHM
        % opened by name can do it by itself in get_data, set_data and
        % get_counter, checking at most once per second. Off by default; on:
        % set_auto_reattach(true) or DAO_SHM_AUTO_REATTACH=1. A SHM created here
        % (the writer) never does.

        function stale = is_stale(obj)
            % IS_STALE true if the file at the SHM's path is no longer the one
            %   this object maps (the SHM was recreated).
            stale = daomex('is_stale', obj.ImagePtr);
        end

        function done = reattach(obj, force)
            % REATTACH re-open from the path if stale (or always, with force):
            %   true if re-opened, false if not needed or not possible yet.
            if nargin < 2
                force = false;
            end
            done = daomex('reattach', obj.ImagePtr, logical(force));
        end

        function set_auto_reattach(obj, on)
            % SET_AUTO_REATTACH turn the automatic follow of a restart on or off.
            daomex('set_auto_reattach', obj.ImagePtr, logical(on));
        end

        function g = generation(obj)
            % GENERATION re-opens so far (shape, type and counter may have changed).
            g = daomex('generation', obj.ImagePtr);
        end

        function close(obj)
            % CLOSE Release the IMAGE structure (semaphores, mapped
            %   metadata, and the struct itself). Called when the last
            %   reference to obj is cleared; closing twice is harmless.

            if ~isempty(obj.ImagePtr) && obj.ImagePtr ~= 0
                daomex('close_shm', obj.ImagePtr);
                obj.ImagePtr = uint64(0);
            end
        end

        function delete(obj)
            % DELETE Called by MATLAB when the last reference is cleared.
            obj.close();
        end
    end
end
